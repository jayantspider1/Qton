"""Test setup: point KIRO's data and workspace at a temporary folder BEFORE kiro is imported."""
import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="kiro_test_"))
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)
os.environ["KIRO_DATA_DIR"] = str(_TMP / "data")
os.environ["KIRO_WORKSPACE"] = str(_TMP / "workspace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from kiro import paths  # noqa: E402


@pytest.fixture()
def tmp_root():
    paths.ensure_dirs()
    return _TMP


@pytest.fixture()
def settings(tmp_root, tmp_path):
    from kiro.settings import Settings
    return Settings(path=tmp_path / "settings.json")


@pytest.fixture()
def policy():
    from kiro.settings import load_policy
    return load_policy()
