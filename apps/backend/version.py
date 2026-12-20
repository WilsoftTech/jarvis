"""The release version and the data format it reads and writes. Keep in step with the build files.

`tests/test_release.py` checks that pyproject.toml, Cargo.toml, package.json and this module agree.
"""

VERSION = "1.1.0"
# Raise when a release changes data in a way an older release cannot read, and add a migration.
DATA_FORMAT = 1
