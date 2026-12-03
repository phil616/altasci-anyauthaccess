"""Check synchronized release versions, current OpenAPI and local documentation links."""

import argparse
import json
import re
import tomllib
from pathlib import Path

from anyauth import __version__
from anyauth.server.config import Settings
from anyauth.server.main import create_app

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--write-openapi", action="store_true")
args = parser.parse_args()
assert tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"] == __version__
android = (root / "clients/android/app/build.gradle.kts").read_text()
assert re.search(r'versionName = "([^"]+)"', android).group(1) == __version__
for name in ["web/console", "examples/node-web-client"]:
    for file in ["package.json", "package-lock.json"]:
        assert json.loads((root / name / file).read_text())["version"] == __version__
settings = Settings(
    _env_file=None,
    app_env="test",
    database_url="postgresql+psycopg://unused:unused@127.0.0.1/unused",
)
schema = create_app(settings).openapi()
path = root / "docs/openapi.json"
if args.write_openapi:
    path.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n")
else:
    assert json.loads(path.read_text()) == schema, "Regenerate docs/openapi.json"
for path in [
    root / "README.md",
    *root.glob("docs/*.md"),
    *root.glob("clients/*/*.md"),
    *root.glob("examples/**/*.md"),
]:
    if "node_modules" in path.parts:
        continue
    for target in re.findall(r"\]\(([^)]+)\)", path.read_text()):
        target = target.split("#")[0]
        if not target or "://" in target or target.startswith("mailto:"):
            continue
        if target.startswith("/"):
            raise AssertionError(f"Absolute documentation link in {path.relative_to(root)}")
        assert (path.parent / target).exists(), f"Broken link in {path.relative_to(root)}: {target}"
print(f"Release {__version__}: versions, API contract and documentation links passed")
