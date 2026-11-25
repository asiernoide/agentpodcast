import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "agent-podcast" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from helpers import write_home  # noqa: E402


@pytest.fixture()
def home(tmp_path):
    return write_home(tmp_path)
