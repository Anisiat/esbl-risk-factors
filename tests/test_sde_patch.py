"""The 2026-11-30 SDE patch script: in sync with the repo, and a no-op on it."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sde_patch_2026_11_30 as patch  # noqa: E402


def test_embedded_new_files_match_the_repo():
    for rel, content in patch.NEW_FILES.items():
        assert (ROOT / rel).read_text() == content, f"{rel}: re-embed it in sde_patch_2026_11_30.py"


def test_repo_already_has_every_change():
    _, report, failures = patch.plan(ROOT)
    assert not failures
    assert all("already done" in line for line in report), report
