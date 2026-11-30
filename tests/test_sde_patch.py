"""The 2026-11-30 SDE patch script: in sync with the repo, and a no-op on it."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sde_patch_2026_11_30 as patch  # noqa: E402


def test_embedded_new_files_match_the_commit_they_came_from():
    for rel, content in patch.NEW_FILES.items():   # later versions reach the SDE through later patches
        assert _git_show(f"9a9cce0:{rel}") == content, f"{rel}: re-embed it in sde_patch_2026_11_30.py"


def test_repo_already_has_every_change():
    _, report, failures = patch.plan(ROOT)
    assert not failures
    assert all("already done" in line for line in report if "new file" not in line), report


GENITAL_VARIANTS = [
    # as in the repo before the patch (section 13 typed exactly)
    r"    - {label: genital, pattern: '\bvagina\b|\bvaginal\b|\bhvs\b|\blvs\b|\bvulva\b|\bvulval\b|\bpenile\b|\biucd\b|\bintrauterine\b'}",
    # section 13 genital words not typed, old comment kept
    r"    - {label: genital, pattern: '\bvagina\b|\bvaginal\b|\bhvs\b|\blvs\b'}   # added 2026-11-26",
    # odd spacing and a different word order
    r"    -  {label: genital,pattern: '\bvulva\b|\bvagina\b|\bvaginal\b|\bhvs\b|\blvs\b|\bpenile\b' }",
]


@pytest.mark.parametrize("variant", GENITAL_VARIANTS)
def test_genital_line_variants_are_patched(tmp_path, variant):
    import re
    import shutil
    import subprocess
    import yaml
    old = subprocess.run(["git", "show", "5cc5446^:config.yaml"], cwd=ROOT, capture_output=True,
                         text=True, check=True).stdout.splitlines()
    i = [k for k, line in enumerate(old) if "label: genital, pattern:" in line]
    assert len(i) == 1
    old[i[0]] = variant
    (tmp_path / "config.yaml").write_text("\n".join(old) + "\n")
    for rel in ("src/esbl_rf/eligibility.py", "src/esbl_rf/steps.py", "src/esbl_rf/export.py"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, tmp_path / rel)

    texts, report, failures = patch.plan(tmp_path)
    assert not failures, failures
    cfg = yaml.safe_load("\n".join(texts[tmp_path / "config.yaml"]) + "\n")
    genital = [g["pattern"] for g in cfg["sites"]["groups"] if g["label"] == "genital"]
    assert len(genital) == 1
    for word in ("penis", "glans", "bartholin", "vulva", "iucd", "intrauterine"):
        assert re.search(genital[0], word), word
    assert genital[0].count(r"\bvagina\b") == 1


MODELS_FILES = ["config.yaml", "src/esbl_rf/export.py", "src/esbl_rf/models.py", "src/esbl_rf/steps.py",
                "scripts/check_prophylaxis_capture.py"]


def _git_show(ref_path):
    import subprocess
    return subprocess.run(["git", "show", ref_path], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def test_models_patch_turns_its_base_into_its_head(tmp_path):
    """Generated patch: applied to the files at 9a74334 it gives exactly the files at 96c28b3."""
    import sde_patch_2026_11_30_models as proph
    for rel in MODELS_FILES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(_git_show(f"9a74334:{rel}"))
    texts, report, failures = proph.plan(tmp_path)
    assert not failures, failures
    assert all("will change" in line for line in report), report
    for rel in MODELS_FILES:
        assert "\n".join(texts[tmp_path / rel]) + "\n" == _git_show(f"96c28b3:{rel}"), rel
    for path, lines in texts.items():              # and then it is a no-op
        path.write_text("\n".join(lines) + "\n")
    _, report, failures = proph.plan(tmp_path)
    assert not failures and all("already done" in line for line in report), report
