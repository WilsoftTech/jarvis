import tomllib
from pathlib import Path


def test_foundation_dependency_boundary():
    root = Path(__file__).resolve().parents[1]
    lock = tomllib.loads((root / "uv.lock").read_text(encoding="utf-8"))
    packages = {item["name"]: item for item in lock["package"]}
    app = packages["jarvis"]
    assert {item["name"] for item in app["dev-dependencies"]["dev"]} == {"ruff", "pytest"}
    deferred = {"fastapi", "httpx", "uvicorn", "ollama", "playwright", "greenlet", "pypdf"}
    assert [dep["name"] for dep in app["optional-dependencies"]["browser"]] == ["playwright"]
    assert [dep["name"] for dep in app["optional-dependencies"]["documents"]] == ["pypdf"]
    assert [dep["name"] for dep in app["optional-dependencies"]["memory"]] == ["numpy"]
    assert "dependencies" not in packages["pypdf"]
    pending = [app]
    seen = set()
    while pending:
        package = pending.pop()
        if package["name"] in seen:
            continue
        seen.add(package["name"])
        pending.extend(packages[dep["name"]] for dep in package.get("dependencies", []))
    assert {"pydantic", "pydantic-settings"} <= seen
    assert seen.isdisjoint(deferred)
    assert "numpy" not in seen
    assert {dep["name"] for dep in app["optional-dependencies"]["backend"]} == {
        "fastapi",
        "uvicorn",
        "httpx",
    }
