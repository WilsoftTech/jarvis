"""Build an unsigned NSIS smoke fixture. Never touch signing keys or release output."""

import json
import os
import shutil
import tempfile
from pathlib import Path

from apps.backend import release
from apps.backend.version import VERSION
from scripts import build_release as build

OUTPUT = build.ROOT / "build" / "ci"


def fixture_config(stage: Path) -> dict:
    relative = os.path.relpath(stage, build.TAURI).replace(os.sep, "/")
    return {
        "version": VERSION,
        "bundle": {
            "resources": {f"{relative}/app/": "app/", f"{relative}/runtime/": "runtime/"},
        },
    }


def main() -> None:
    if os.name != "nt":
        raise SystemExit("NSIS smoke builds require Windows")
    env = build.tool_env()
    target = OUTPUT / "target"
    env["CARGO_TARGET_DIR"] = str(target)
    files = build.source_files(allow_dirty=False)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUTPUT) as folder:
        stage = Path(folder)
        build.stage_app(stage, files, VERSION)
        build.stage_runtime(stage, env)
        build.finalize_payload(stage, VERSION, env)
        config = stage / "tauri.json"
        config.write_text(json.dumps(fixture_config(stage)), encoding="utf-8")
        installer = target / "debug/bundle/nsis" / f"JARVIS_{VERSION}_x64-setup.exe"
        installer.unlink(missing_ok=True)
        build.run(
            [
                "npx.cmd",
                "--no-install",
                "tauri",
                "build",
                "--ci",
                "--debug",
                "--bundles",
                "nsis",
                "--config",
                "src-tauri/tauri.release.conf.json",
                "--config",
                str(config),
                "--",
                "--locked",
            ],
            cwd=build.DESKTOP,
            env=env,
        )
        if not installer.is_file() or not release.verify(stage).ok:
            raise build.BuildError("Missing installer or changed payload")
        smoke = OUTPUT / "smoke"
        smoke.mkdir(exist_ok=True)
        shutil.copyfile(stage / "app" / release.RELEASE_MANIFEST, smoke / "release.json")
        shutil.copyfile(installer, smoke / "unsigned-test-only.exe")
        print("Unsigned installer ready for disposable Windows smoke checks.")


if __name__ == "__main__":
    main()
