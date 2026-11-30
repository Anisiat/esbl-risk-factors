"""Tests for specimen-site grouping (``esbl_rf.sites``)."""
from __future__ import annotations

import pandas as pd
import pytest

from esbl_rf.sites import group_specimen_site


def group(cfg, site, culture_type=None):
    df = pd.DataFrame({"site": [site], "culture_type": [culture_type]})
    return group_specimen_site(df, cfg)["site_grouped"].iloc[0]


@pytest.mark.parametrize("site, culture_type, expected", [
    ("Blood", None, "blood"),
    ("peripheral blood", "Blood Culture", "blood"),
    ("MSU urine", None, "urine"),
    ("catheter tip", None, "tips_devices"),
    ("Bronchoalveolar lavage", None, "sputum"),
    ("wound swab", None, "wound"),
    ("pus", None, "wound"),
    ("pleural fluid", None, "drain"),
    ("tissue/biopsy", None, "tissue/biopsy"),
    ("tissue-biopsy", None, "tissue/biopsy"),
    ("high vaginal swab", "High vaginal culture", "genital"),
    ("vagina", None, "genital"),
    ("HVS", None, "genital"),
    ("low vaginal swab", None, "genital"),
    ("vaginal wound swab", None, "wound"),
    ("abdomen", None, "wound"),
    ("abdominal swab", None, "wound"),
    ("biliary tract", None, "drain"),
    ("endotracheal secretions", None, "sputum"),
    ("abdominal drain", None, "drain"),
    ("abdominal fluid", None, "drain"),
    ("abdominal tissue", None, "tissue/biopsy"),
    ("endotracheal tube tip", None, "tips_devices"),
    ("biliary tissue", None, "tissue/biopsy"),
    ("back", None, "wound"),
    ("foot - right", None, "wound"),
    ("breast r", None, "wound"),
    ("sacral", None, "wound"),
    ("stoma", None, "wound"),
    ("chest drain", None, "drain"),
    ("aspirate", None, "drain"),
    ("endotracheal aspirate", None, "sputum"),
    ("abdominal aspirate", None, "drain"),
    ("bone", None, "tissue/biopsy"),
    ("white port", None, "tips_devices"),
    ("port site", None, "other"),
    ("vulva", None, "genital"),
    ("vulval swab", None, "genital"),
    ("penile swab", "penile surface swab mcs", "genital"),
    ("intrauterine contraceptive device", "iucd culture", "genital"),
    ("swab", "tracheostomy mcs", "sputum"),
    ("swab", "mouth culture", "other"),
    ("eye l", "eye culture", "other"),
    ("skin swab", "skin culture", "other"),
    ("swab", None, "other"),
    ("throat swab", None, "other"),
    ("t tube device", None, "tips_devices"),
    ("stent", None, "tips_devices"),
    ("penis", None, "genital"),
    ("glans", None, "genital"),
    ("bartholin cyst", None, "genital"),
    ("leg r", None, "wound"),
    ("leg - right", None, "wound"),
    ("tibia l", None, "wound"),
    ("thigh", None, "wound"),
    ("arm r", None, "wound"),
    ("hip r", None, "wound"),
    ("wrist", None, "wound"),
    ("buttock - right", None, "wound"),
    ("hip", "joint fluid culture", "drain"),
    ("prostate", None, "other"),
    (None, None, "other"),
    ("bloodstream", None, "other"),
])
def test_site_is_grouped(cfg, site, culture_type, expected):
    assert group(cfg, site, culture_type) == expected


def test_culture_type_is_used_when_site_is_blank(cfg):
    assert group(cfg, None, "Blood culture") == "blood"


def test_earlier_group_wins_when_several_match(cfg):
    """urine is listed before tips_devices, so 'urine catheter' is urine."""
    assert group(cfg, "urine catheter") == "urine"


def test_extra_whitespace_and_case_are_ignored(cfg):
    assert group(cfg, "  WOUND   Swab ") == "wound"


def test_patterns_come_from_config(cfg):
    cfg["sites"]["groups"].append({"label": "throat", "pattern": r"\bthroat\b"})
    cfg["sites"]["hierarchy"].insert(-1, "throat")
    assert group(cfg, "throat swab") == "throat"


def test_input_is_not_modified_and_index_kept(cfg):
    df = pd.DataFrame({"site": ["blood", "urine"], "culture_type": [None, None]}, index=[4, 9])
    before = df.copy()
    out = group_specimen_site(df, cfg)
    pd.testing.assert_frame_equal(df, before)
    assert list(out.index) == [4, 9]


def test_missing_column_raises(cfg):
    with pytest.raises(ValueError, match="culture_type"):
        group_specimen_site(pd.DataFrame({"site": ["blood"]}), cfg)
