import os
from pathlib import Path

from ffsim.paths import PROJECT_ROOT


PACKAGE_DIR = Path(__file__).resolve().parent
FORMATS_FILE = PACKAGE_DIR / "formats.json"
OUTPUT_DIR = PROJECT_ROOT / "output" / "prospect_grades"


def data_root():
    """Data root outside the repository, so every checkout and worktree shares it (PG-002).

    PROSPECT_GRADES_DATA_DIR moves it (for example to nexus).
    """
    configured = os.environ.get("PROSPECT_GRADES_DATA_DIR")
    return Path(configured) if configured else Path.home() / ".local" / "share" / "prospect_grades" / "data"


def raw_dir():
    return data_root() / "raw"


def derived_dir():
    return data_root() / "derived"
