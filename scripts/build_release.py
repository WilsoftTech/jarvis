"""Build the signed per-user Windows installer for one release.

    uv run --locked python -B -m scripts.build_release [--version X.Y.Z] [--allow-dirty]

Stages program files (backend source, the pinned embeddable Python and the locked runtime
packages), writes the release manifest, builds the Tauri desktop shell and NSIS installer,
and defaults to test signing under build/release/<version>/.
--plan-production validates inputs offline. --sign-production requires an explicitly
selected certificate and timestamp service and writes under build/production/.

--version builds a test release with another version number, for upgrade and rollback
checks. It changes only the version recorded in the staged files and the installer.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from apps.backend import release
from apps.backend.version import VERSION
from scripts.release_signing import ProductionSigner, SigningError, checked, require_callbacks

DESKTOP = ROOT / "apps" / "desktop"
TAURI = DESKTOP / "src-tauri"
OUTPUT = ROOT / "build" / "release"
PRODUCTION = ROOT / "build" / "production"
PYTHON_VERSION = "3.14.11"
EMBED = ROOT / ".tools" / "python-embed" / f"python-{PYTHON_VERSION}-embed-amd64.zip"
# SHA-256 of the python.org download, recorded when it was approved on 19 Dec 2026.
EMBED_SHA256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
EXTRAS = ("backend", "documents", "voice")
CERT_SUBJECT = "CN=Wilsoft Labs JARVIS Test Signing"
PTH = "python314.zip\r\n.\r\nLib\\site-packages\r\n..\\app\r\n"


class BuildError(Exception):
    pass


def run(command: list[str], *, cwd: Path = ROOT, env: dict | None = None) -> str:
    result = subprocess.run(
        command, check=False, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8"
    )
    if result.returncode:
        sys.stderr.write(result.stdout[-4000:] + result.stderr[-4000:])
        raise BuildError(f"{Path(command[0]).name} failed with exit code {result.returncode}")
    return result.stdout


def tool_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("JARVIS")}
    cargo = ROOT / ".tools" / "cargo"
    if (cargo / "bin" / "cargo.exe").is_file():
        env["CARGO_HOME"] = str(cargo)
        env["RUSTUP_HOME"] = str(ROOT / ".tools" / "rustup")
        env["PATH"] = f"{cargo / 'bin'};{env['PATH']}"
    return env


def uv() -> str:
    local = ROOT / ".tools" / "bin" / "uv.exe"
    return str(local) if local.is_file() else (shutil.which("uv") or "uv")


def signtool() -> Path:
    kits = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    found = sorted((kits / "Windows Kits" / "10" / "bin").glob("10.*/x64/signtool.exe"))
    if not found:
        raise BuildError("signtool.exe not found. Install the Windows SDK signing tools.")
    return found[-1]


def certificate(thumbprint: str | None) -> str:
    if thumbprint:
        if not re.fullmatch(r"[0-9A-Fa-f]{40}", thumbprint):
            raise BuildError("Expected a 40-character certificate thumbprint")
        return thumbprint.upper()
    script = (
        "Get-ChildItem Cert:\\CurrentUser\\My -CodeSigningCert | "
        f"Where-Object {{ $_.Subject -eq '{CERT_SUBJECT}' -and $_.NotAfter -gt (Get-Date) }} | "
        "Sort-Object NotAfter -Descending | Select-Object -First 1 -ExpandProperty Thumbprint"
    )
    found = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]).strip()
    if not re.fullmatch(r"[0-9A-F]{40}", found):
        raise BuildError("No signing certificate. Run scripts/release_cert.ps1 first.")
    return found


def source_files(allow_dirty: bool) -> list[str]:
    tracked = run(["git", "ls-files", "apps/backend"]).split("\n")
    if not allow_dirty:
        if run(["git", "status", "--porcelain", "--", "apps", "pyproject.toml", "uv.lock"]):
            raise BuildError(
                "Commit or stash changes first, or pass --allow-dirty for a test build"
            )
        return [f for f in tracked if f]
    others = run(["git", "ls-files", "--others", "--exclude-standard", "apps/backend"])
    return sorted({f for f in tracked + others.split("\n") if f and (ROOT / f).is_file()})


def stage_app(stage: Path, files: list[str], version: str) -> None:
    for name in files:
        target = stage / "app" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    if version != VERSION:
        module = stage / "app" / "apps" / "backend" / "version.py"
        text = module.read_text(encoding="utf-8")
        patched = text.replace(f'VERSION = "{VERSION}"', f'VERSION = "{version}"')
        if patched == text:
            raise BuildError("Cannot set the test version")
        module.write_text(patched, encoding="utf-8", newline="\n")


def stage_runtime(stage: Path, env: dict) -> None:
    if not EMBED.is_file() or release.sha256(EMBED) != EMBED_SHA256:
        raise BuildError(f"Missing or unexpected {EMBED.name}. See docs/phases/phase-15.md.")
    runtime = stage / "runtime"
    with zipfile.ZipFile(EMBED) as archive:
        archive.extractall(runtime)
    (runtime / "python314._pth").write_text(PTH, encoding="ascii", newline="")
    requirements = stage.parent / f"{stage.name}-requirements.txt"
    extras = [arg for extra in EXTRAS for arg in ("--extra", extra)]
    run(
        [uv(), "export", "--locked", "--no-dev", "--no-emit-project", *extras,
         "--format", "requirements.txt", "--output-file", str(requirements)],
        env=env,
    )  # fmt: skip
    run(
        [uv(), "pip", "install", "--target", str(runtime / "Lib" / "site-packages"),
         "--python", str(ROOT / ".venv" / "Scripts" / "python.exe"),
         "--link-mode", "copy", "--require-hashes", "--no-deps", "--only-binary", ":all:", "--no-compile",
         "--no-config", "-r", str(requirements)],
        env=env,
    )  # fmt: skip
    # Console launchers are unsigned and unused. JARVIS runs modules with python.exe.
    for folder in ("bin", "Scripts"):
        shutil.rmtree(runtime / "Lib" / "site-packages" / folder, ignore_errors=True)
    requirements.unlink()


def sign_voice_libraries(
    stage: Path, thumbprint: str, production: ProductionSigner | None = None
) -> None:
    """Sign private copies before hashing. Tauri otherwise signs DLLs during bundling."""
    packages = stage / "runtime" / "Lib" / "site-packages"
    patterns = ("ggml-*.dll", "whisper-*.dll", "numpy.libs/libscipy_openblas*.dll")
    libraries = [path for pattern in patterns for path in packages.glob(pattern)]
    if len(libraries) != 5 or any(path.stat().st_nlink != 1 for path in libraries):
        raise BuildError("Expected five private native voice libraries")
    if production:
        for library in libraries:
            production.sign(library)
        return
    run(
        [
            str(signtool()),
            "sign",
            "/sha1",
            thumbprint,
            "/fd",
            "SHA256",
            "/q",
            *(str(path) for path in libraries),
        ]
    )


def compile_payload(stage: Path, env: dict) -> None:
    """Precompile once so every desktop question starts without compiling."""
    run(
        [str(stage / "runtime" / "python.exe"), "-E", "-s", "-m", "compileall", "-q", "-j", "0",
         "--invalidation-mode", "unchecked-hash", "app", "runtime/Lib/site-packages"],
        cwd=stage,
        env=env,
    )  # fmt: skip


def finalize_payload(stage: Path, version: str, env: dict) -> None:
    compile_payload(stage, env)
    # Exercise native wheels under the isolated embedded interpreter before signing.
    run(
        [
            str(stage / "runtime" / "python.exe"),
            "-B",
            "-c",
            "import numpy, pywhispercpp.model, apps.backend.hands.pipe, apps.backend.voice.pipe",
        ],
        cwd=stage,
        env=env,
    )
    manifest = release.build_manifest(stage, version=version, python=PYTHON_VERSION)
    (stage / "app" / release.RELEASE_MANIFEST).write_text(
        json.dumps(manifest, sort_keys=True, indent=1), encoding="utf-8"
    )
    print(f"Staged {len(manifest['files'])} program files for {version}.")


def bundle(
    stage: Path,
    version: str,
    thumbprint: str,
    env: dict,
    production: ProductionSigner | None = None,
) -> Path:
    run(["npm.cmd", "run", "build"], cwd=DESKTOP, env=env)
    relative = os.path.relpath(stage, TAURI).replace("\\", "/")
    dynamic = {
        "version": version,
        "bundle": {
            "resources": {f"{relative}/app/": "app/", f"{relative}/runtime/": "runtime/"},
            "windows": {
                "signCommand": production.callback()
                if production
                else {
                    "cmd": str(signtool()),
                    "args": ["sign", "/sha1", thumbprint, "/fd", "SHA256", "/q", "%1"],
                }
            },
        },
    }
    config = stage.parent / f"{stage.name}-tauri.json"
    config.write_text(json.dumps(dynamic), encoding="utf-8")
    configs = ["--config", "src-tauri/tauri.release.conf.json", "--config", str(config)]
    tauri = ["npx.cmd", "--no-install", "tauri"]
    target = Path(env["CARGO_TARGET_DIR"]) if production else TAURI / "target"
    try:
        # The bundler signs the installer and uninstaller. The executable it packs is the
        # compiled file itself, so sign that between compiling and bundling.
        run([*tauri, "build", "--no-bundle", "--ci", *configs], cwd=DESKTOP, env=env)
        exe = target / "release" / "jarvis-desktop.exe"
        if production:
            # Cargo can hardlink its output to a file in deps. Sign a private copy.
            if not exe.is_symlink() and exe.stat().st_nlink > 1:
                private = exe.with_suffix(".private")
                with exe.open("rb") as source, private.open("xb") as dest:
                    shutil.copyfileobj(source, dest)
                private.replace(exe)
            production.sign(exe)
        else:
            run([str(signtool()), "sign", "/sha1", thumbprint, "/fd", "SHA256", "/q", str(exe)])
        if signer(exe) != thumbprint:
            raise BuildError("The desktop executable is not signed with the release certificate")
        if production:
            scratch = target / "nsis-temp"
            scratch.mkdir()
            env = dict(env, TMP=str(scratch), TEMP=str(scratch))
        run([*tauri, "bundle", "--bundles", "nsis", "--ci", *configs], cwd=DESKTOP, env=env)
    finally:
        config.unlink(missing_ok=True)
    installer = target / "release" / "bundle" / "nsis" / f"JARVIS_{version}_x64-setup.exe"
    if not installer.is_file():
        raise BuildError("The installer was not produced")
    if production:
        require_callbacks(target)
        checked(production.verify_args(exe))
        checked(production.verify_args(installer))
    return installer


def signer(path: Path) -> str:
    literal = str(path).replace("'", "''")
    script = f"(Get-AuthenticodeSignature -LiteralPath '{literal}').SignerCertificate.Thumbprint"
    return run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]).strip()


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], allow_abbrev=False)
    parser.add_argument("--version", default=VERSION)
    parser.add_argument("--thumbprint")
    parser.add_argument("--allow-dirty", action="store_true")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--plan-production", action="store_true", help="Offline argument check only")
    modes.add_argument(
        "--sign-production", action="store_true", help="Use the selected key and timestamp service"
    )
    parser.add_argument("--timestamp-url")
    options = parser.parse_args(arguments)
    if not re.fullmatch(r"\d+\.\d+\.\d+", options.version):
        parser.error("--version needs three numeric components")
    try:
        if os.name != "nt":
            raise BuildError("Release builds need Windows")
        production = None
        output = OUTPUT
        if options.plan_production or options.sign_production:
            if options.allow_dirty or options.version != VERSION:
                raise BuildError("Production requires the source version and a clean checkout")
            if not options.thumbprint or not options.timestamp_url:
                raise BuildError("Production requires --thumbprint and --timestamp-url")
            thumbprint = options.thumbprint.upper()
            production = ProductionSigner(signtool(), thumbprint, options.timestamp_url)
            if options.plan_production:
                print("Offline plan only. No key, trust, timestamp or signing checks performed.")
                print(
                    f"JARVIS {VERSION}: five native libraries, desktop, NSIS plugins, installer and uninstaller"
                )
                print(
                    "SHA256 signatures and RFC 3161 timestamps. Verify every signature and reject warnings."
                )
                return 0
            output = PRODUCTION
            if (output / VERSION).exists():
                raise BuildError("Production output already exists")
            if run(["git", "status", "--porcelain"]).strip():
                raise BuildError("Production requires a clean checkout")
        else:
            if options.timestamp_url is not None:
                raise BuildError("Select a production mode to use --timestamp-url")
            thumbprint = certificate(options.thumbprint)
        env = tool_env()
        files = source_files(options.allow_dirty)
        stage = output / "stage" / options.version
        if production:
            env["CARGO_TARGET_DIR"] = str(output / "target" / VERSION)
            if stage.exists() or Path(env["CARGO_TARGET_DIR"]).exists():
                raise BuildError("Production staging or target folder already exists")
            production.check_certificate()
        else:
            shutil.rmtree(stage, ignore_errors=True)
        stage.mkdir(parents=True)
        stage_app(stage, files, options.version)
        stage_runtime(stage, env)
        sign_voice_libraries(stage, thumbprint, production)
        finalize_payload(stage, options.version, env)
        installer = bundle(stage, options.version, thumbprint, env, production)
        if not release.verify(stage).ok:
            raise BuildError("Program files changed during bundling")
        if signer(installer) != thumbprint:
            raise BuildError("The installer is not signed with the release certificate")
        out = output / options.version
        if not production:
            shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        if not production:
            # Cargo reuses this path on the next build. Keep a private copy per test version.
            shutil.copy2(TAURI / "target/release/jarvis-desktop.exe", out / "jarvis-desktop.exe")
        shutil.copy2(installer, out / installer.name)
        shutil.copy2(stage / "app" / release.RELEASE_MANIFEST, out / "release.json")
        digest = hashlib.sha256((out / installer.name).read_bytes()).hexdigest()
        (out / "SHA256SUMS.txt").write_text(f"{digest}  {installer.name}\n", encoding="ascii")
        print(f"Signed installer: {out / installer.name}")
        print(f"SHA-256 {digest}")
        return 0
    except (OSError, subprocess.TimeoutExpired):
        print("Release build failed: file or signing tool unavailable", file=sys.stderr)
        return 1
    except (BuildError, release.ReleaseError, SigningError) as exc:
        print(f"Release build failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
