import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def data_directory():
    if configured := os.environ.get("HOTEL_HEALTH_CHECKER_DATA_DIR"):
        return Path(configured).expanduser()
    if windows_profile := os.environ.get("LOCALAPPDATA"):
        return Path(windows_profile) / "HotelHealthChecker"
    return Path.home() / ".hotel-health-checker"


def replace_file(path, *parts):
    """Commit a complete file so concurrent readers see the old or new version."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        staging = Path(temporary.name)
        try:
            for part in parts:
                temporary.write(part)
            temporary.close()
            os.replace(staging, path)
        finally:
            staging.unlink(missing_ok=True)
