"""Windows SDK signing policy shared by the builder and Tauri's signing callback."""

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

TEST_CERT = "08F21E118597DC285E7179944E442ED879476C1F"
PLUGINS = ("NSISdl.dll", "StartMenu.dll", "System.dll", "nsDialogs.dll", "nsis_tauri_utils.dll")
PLUGIN_DIR = Path("release/nsis/x64/Plugins/x86-unicode")


class SigningError(Exception):
    """A safe diagnostic with no certificate store or endpoint details."""


def checked(args: list[str]) -> None:
    # SignTool returns 2 for warnings, including a missing timestamp.
    result = subprocess.run(args, capture_output=True, check=False, timeout=180)
    if result.returncode != 0:
        raise SigningError("Production certificate, signing or verification check failed")


@dataclass(frozen=True)
class ProductionSigner:
    tool: Path
    thumbprint: str
    timestamp: str

    def __post_init__(self) -> None:
        if not re.fullmatch("[0-9A-F]{40}", self.thumbprint) or self.thumbprint == TEST_CERT:
            raise SigningError("Select a production certificate by its full thumbprint")
        # Only explicit HTTPS endpoints. No credentials, queries or shell syntax.
        if not re.fullmatch(
            r"https://(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,63}(?:/[a-zA-Z0-9._/-]*)?",
            self.timestamp,
        ):
            raise SigningError("Provide an HTTPS timestamp service without credentials or query")

    def check_certificate(self) -> None:
        # The only substitution is a validated hexadecimal store identifier.
        script = (
            "$ErrorActionPreference='Stop';"
            f"$c=Get-Item -LiteralPath 'Cert:\\CurrentUser\\My\\{self.thumbprint}';"
            "$eku=$c.Extensions | Where-Object {$_.Oid.Value -eq '2.5.29.37'};"
            "if (!$c.HasPrivateKey -or $c.Subject -eq $c.Issuer -or "
            "$c.Subject -eq 'CN=Wilsoft Labs JARVIS Test Signing' -or "
            "$c.NotBefore -gt (Get-Date) -or $c.NotAfter -le (Get-Date) -or "
            "$eku.EnhancedKeyUsages.Value -notcontains '1.3.6.1.5.5.7.3.3' -or "
            "!$c.Verify()) {exit 1}"
        )
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        checked([str(shell), "-NoProfile", "-NonInteractive", "-Command", script])

    def sign_args(self, path: Path) -> list[str]:
        return [
            str(self.tool),
            "sign",
            "/sha1",
            self.thumbprint,
            "/fd",
            "SHA256",
            "/tr",
            self.timestamp,
            "/td",
            "SHA256",
            "/q",
            str(path),
        ]

    def verify_args(self, path: Path) -> list[str]:
        return [
            str(self.tool),
            "verify",
            "/pa",
            "/all",
            "/tw",
            "/sha1",
            self.thumbprint,
            "/q",
            str(path),
        ]

    def sign(self, path: Path, *, uninstaller: bool = False) -> None:
        if (
            (not uninstaller and path.suffix.lower() not in {".dll", ".exe"})
            or path.is_symlink()
            or not path.is_file()
            or path.stat().st_nlink != 1
        ):
            raise SigningError("Expected a private executable or library")
        with path.open("rb") as stream:
            if stream.read(2) != b"MZ":
                raise SigningError("Expected Windows executable content")
        checked(self.sign_args(path))
        checked(self.verify_args(path))

    def callback(self) -> dict:
        return {
            "cmd": sys.executable,
            "args": [
                "-I",
                "-B",
                str(Path(__file__).resolve()),
                "--sign-bundle-file",
                str(self.tool),
                self.thumbprint,
                self.timestamp,
                "%1",
            ],
        }


def bundle_role(target: Path, path: Path) -> str:
    """The builder allocates a new Cargo target named after the release version."""
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", target.name) or path.is_symlink():
        raise SigningError("Unexpected bundle target")
    resolved = path.resolve(strict=True)
    if resolved == target / "release/jarvis-desktop.exe":
        return "desktop"
    if resolved == target / "release/bundle/nsis" / f"JARVIS_{target.name}_x64-setup.exe":
        return "installer"
    for plugin in PLUGINS:
        if resolved == target / PLUGIN_DIR / plugin:
            return plugin
    if resolved.parent == target / "nsis-temp" and re.fullmatch(
        r"nst[0-9a-f]{1,8}\.tmp", resolved.name, re.IGNORECASE
    ):
        return "uninstaller"
    raise SigningError("Unexpected bundle file")


def require_callbacks(target: Path) -> None:
    # The desktop is signed directly before bundling. Tauri may skip signed files.
    for role in (*PLUGINS, "uninstaller", "installer"):
        marker = target / f"{role}.verified"
        if marker.is_symlink() or not marker.is_file():
            raise SigningError(f"Missing NSIS {role} verification")


def main(args: list[str]) -> int:
    if len(args) != 5 or args[0] != "--sign-bundle-file":
        return 2
    try:
        signer = ProductionSigner(Path(args[1]), args[2], args[3])
        target = Path(os.environ["CARGO_TARGET_DIR"]).resolve(strict=True)
        path = Path(args[4])
        role = bundle_role(target, path)
        marker = target / f"{role}.verified"
        if marker.exists() or marker.is_symlink():
            raise SigningError("Duplicate bundle callback")
        signer.check_certificate()
        signer.sign(path, uninstaller=role == "uninstaller")
        marker.touch(exist_ok=False)
    except (SigningError, OSError, KeyError, subprocess.TimeoutExpired):
        print("Bundle signing failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
