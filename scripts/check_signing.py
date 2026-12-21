"""Exercise Tauri's NSIS callbacks with a disposable unsigned desktop copy."""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import release_signing as signing

PIN = "1" * 40
URL = "https://timestamp.example.invalid"


def record(args: list[str]) -> int:
    if len(args) != 5 or args[1:4] != ["unused.exe", PIN, URL]:
        return 2
    calls: list[list[str]] = []
    with (
        patch.object(signing.subprocess, "run", side_effect=AssertionError("Unexpected process")),
        patch.object(signing, "checked", calls.append),
    ):
        status = signing.main(args)
    if status or [cmd[1] for cmd in calls] != ["-NoProfile", "sign", "verify"]:
        return 1
    return 0


def check_cache(cache: Path) -> None:
    nsis = cache / "NSIS-3.13"
    utils = cache / "NSIS-plugins/nsis_tauri_utils-0.6.1"
    required = [nsis / "makensis.exe", utils / "nsis_tauri_utils.sha256"]
    for plugin in signing.PLUGINS:
        root = utils if plugin == "nsis_tauri_utils.dll" else nsis
        required.append(root / "Plugins/x86-unicode" / plugin)
    if not all(path.is_file() for path in required):
        raise signing.SigningError("Missing cached NSIS tools")


def probe() -> None:
    from scripts import build_release as build

    output = build.ROOT / "build/ci"
    source = output / "target/debug/jarvis-desktop.exe"
    if os.name != "nt" or not source.is_file():
        raise signing.SigningError("Prepare the unsigned Windows CI desktop build first")
    check_cache(Path(os.environ["LOCALAPPDATA"]) / "tauri")
    with tempfile.TemporaryDirectory(dir=output) as folder:
        target = Path(folder) / build.VERSION
        desktop = target / "release/jarvis-desktop.exe"
        desktop.parent.mkdir(parents=True)
        shutil.copyfile(source, desktop)
        scratch = target / "nsis-temp"
        scratch.mkdir()
        env = dict(
            build.tool_env(),
            CARGO_TARGET_DIR=str(target),
            TMP=str(scratch),
            TEMP=str(scratch),
            CARGO_NET_OFFLINE="true",
            npm_config_offline="true",
            HTTPS_PROXY="http://127.0.0.1:1",
            HTTP_PROXY="http://127.0.0.1:1",
            NO_PROXY="",
        )
        callback = signing.ProductionSigner(Path("unused.exe"), PIN, URL).callback()
        callback["args"][2] = str(Path(__file__).resolve())
        config = target / "probe.json"
        config.write_text(
            json.dumps(
                {"version": build.VERSION, "bundle": {"windows": {"signCommand": callback}}}
            ),
            encoding="utf-8",
        )
        build.run(
            [
                "npx.cmd",
                "--no-install",
                "tauri",
                "bundle",
                "--ci",
                "--bundles",
                "nsis",
                "--config",
                "src-tauri/tauri.release.conf.json",
                "--config",
                str(config),
            ],
            cwd=build.DESKTOP,
            env=env,
        )
        signing.require_callbacks(target)
        if not (target / "desktop.verified").is_file():
            raise signing.SigningError("Missing unsigned desktop callback")
    print("All eight NSIS callbacks recorded. No certificate or signing commands ran.")


if __name__ == "__main__":
    if sys.argv[1:]:
        raise SystemExit(record(sys.argv[1:]))
    from scripts.build_release import BuildError

    try:
        probe()
    except (signing.SigningError, BuildError) as exc:
        raise SystemExit(str(exc)) from None
    except (OSError, KeyError):
        raise SystemExit("Offline callback check failed. Check the prepared CI tools.") from None
