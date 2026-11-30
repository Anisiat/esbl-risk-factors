"""End to end: synthetic CSVs in, every checkpoint out (no real data)."""
import sys
from pathlib import Path

import pandas as pd
import pytest

from esbl_rf.cohort_derivation import derivation_table, reset_derivation
from esbl_rf.steps import MODEL_OUTPUTS, STEPS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "synthetic"))
from generate import generate  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_prophylaxis_capture import run_checks  # noqa: E402


@pytest.fixture
def run_cfg(cfg, tmp_path):
    """The real config, pointed at a temporary folder holding synthetic raw CSVs."""
    raw = tmp_path / "raw"
    generate(raw, n_patients=400, seed=3)
    cfg["paths"]["raw_dir"], cfg["paths"]["interim_dir"] = raw, tmp_path / "interim"
    cfg["paths"]["export_dir"] = tmp_path / "export"     # never the real outputs/export
    cfg["raw_csv"] = {name: raw / path.name for name, path in cfg["raw_csv"].items()}
    cfg["demographics"]["ethnicity_min_count"] = 5
    return cfg


def test_full_run_produces_every_checkpoint(run_cfg):
    reset_derivation(run_cfg)
    for run in STEPS.values():
        run(run_cfg)
    interim = run_cfg["paths"]["interim_dir"]
    for name in ("microbiology_labelled", "eligible_samples", "episodes", "episode_exposures", "episode_comorbidity", "episode_clinical", "cohort_derivation", "flowchart",
                 "table1", "table1_supplement", *MODEL_OUTPUTS):
        assert (interim / f"{name}.csv").is_file(), name

    com = pd.read_csv(interim / "episode_comorbidity.csv")
    assert len(com) == len(pd.read_csv(interim / "episode_exposures.csv"))
    assert com["cci_score"].ge(0).all() and set(com["cci_group"].unique()) <= {"0", "1-2", ">=3"}
    assert com["myocardial_infarction"].sum() > 0
    assert com["dementia"].sum() > 0, "17-digit SNOMED code did not match: was diagnosis_code_snomed read as text?"

    clin = pd.read_csv(interim / "episode_clinical.csv")
    assert len(clin) == len(com)
    assert clin["past_abx"].isin([0, 1]).all() and 0 < clin["past_abx"].sum() < len(clin)
    groups = set(clin["prophylaxis_group"])
    assert {"cefuroxime +/- metronidazole", "co-amoxiclav-based", "no_prophylaxis"} <= groups
    assert not clin["prophylaxis"].fillna("").str.contains("fluconazole|ciprofloxacin").any()
    temp = clin["temperature"].dropna()
    assert temp.between(30, 45).all() and len(temp) > len(clin) / 2   # Fahrenheit value dropped
    assert clin["crp"].notna().any() and clin["crp"].isna().any()
    assert clin["in_hosp_mortality"].sum() > 0

    report = run_checks(run_cfg)                       # prophylaxis capture checks run on the outputs
    assert "1. No recorded prophylaxis by specialty" in report and "5. Surgeries with no recorded" in report
    assert "6. No recorded prophylaxis by quarter, 2018-2019" in report and "2019Q1" in report

    out = pd.read_csv(interim / "episode_exposures.csv")
    assert len(out) > 20
    assert out["infection_id"].is_unique
    assert set(out["esbl_status"].unique()) <= {0, 1}
    assert {"ethnicity_desc", "gender", "inpatient_exposure_90d", "prior_positive_esbl"} <= set(out.columns)
    assert out["inpatient_exposure_90d"].sum() > 0 and out["prior_positive_esbl"].sum() > 0
    assert out["site"].notna().all()

    steps = derivation_table(run_cfg)
    assert steps["n_patients"].is_monotonic_decreasing
    assert steps["step"].iloc[0] == "samples collected in infection spells"
    assert steps["n_esbl_pos"].iloc[-1] > 0

    t1 = pd.read_csv(interim / "table1.csv")
    assert t1.loc[0, "overall_n"] == len(clin)
    assert (t1["esbl_pos_n"].fillna(0) + t1["non_esbl_n"].fillna(0) == t1["overall_n"].fillna(0)).all()
    listed = {c for cols in run_cfg["table1"]["blocks"].values() for c in cols}
    assert set(t1["variable"]) == listed | {"N"}
    supp = pd.read_csv(interim / "table1_supplement.csv")
    assert set(supp["variable"]) - {"N"} == set(run_cfg["table1"]["supplementary_conditions"])

    terms = pd.read_csv(interim / "model_terms.csv")
    sens_models = {"sens_no_other_site"} | ({"sens_ethnicity_desc_missing"} if "ethnicity_desc" in set(
        pd.read_csv(interim / "model_selection.csv").query("selected")["variable"]) else set())
    assert set(terms["model"]) == {"primary", "first_episode", "prophylaxis_univariable", "prophylaxis_period",
                                   *sens_models}
    assert terms["odds_ratio"].gt(0).all() and (terms["ci_lower"] <= terms["ci_upper"]).all()
    diag = pd.read_csv(interim / "model_diagnostics.csv").set_index("model")
    assert diag.loc["first_episode", "n_used"] <= diag.loc["first_episode", "n_clusters"]
    assert diag.loc["primary", "n_used"] <= len(clin)
    sel = pd.read_csv(interim / "model_selection.csv")
    chosen = set(sel.loc[sel["selected"], "variable"])
    full = terms[terms["model"].isin(["primary", "first_episode"])]
    assert set(full["variable"]) == chosen
    proph_var = run_cfg["logistic_regression"]["prophylaxis_period"]["variable"]
    assert proph_var not in set(sel["variable"]) and proph_var not in set(full["variable"])
    period = terms[terms["model"] == "prophylaxis_period"]
    assert set(period["variable"]) == chosen | {proph_var}
    assert set(terms.loc[terms["model"] == "prophylaxis_univariable", "variable"]) == {proph_var}
    assert diag.loc["prophylaxis_period", "n_used"] < diag.loc["primary", "n_used"]
    assert not {"temperature", "crp", "days_from_admission_to_first_culture"} & set(sel["variable"])
    sub = pd.read_csv(interim / "model_subgroups.csv")
    assert set(sub["subgroup"]) == set(run_cfg["logistic_regression"]["subgroups"])

    export = run_cfg["paths"]["export_dir"]
    for name in ("flowchart_counts.csv", "table1.csv", "table1_supplement.csv", "table2.csv", "table_s_definitions.csv",
                 "table_s3_subgroups.csv", "table_s4_prophylaxis.csv", "table_s5_sensitivity.csv",
                 "model_diagnostics.csv", "tables.xlsx", "figure_forest.pdf",
                 "figure_forest.png"):
        assert (export / name).is_file(), name
    for csv in export.glob("*.csv"):
        exported = pd.read_csv(csv, dtype=str, keep_default_na=False)
        assert not {"subject", "infection_id"} & set(exported.columns), csv.name
    t2 = pd.read_csv(export / "table2.csv", dtype=str, keep_default_na=False)
    assert not any(c.startswith("p") for c in t2.columns)
    assert t2["Univariable OR (95% CI)"].str.match(r"^$|^\d+\.\d\d \(").all()
    s4 = pd.read_csv(export / "table_s4_prophylaxis.csv", dtype=str, keep_default_na=False)
    assert len(s4) >= 2 and s4["Adjusted OR (95% CI)"].iloc[1:].str.match(r"^\d+\.\d\d \(").all()

    flow = pd.read_csv(interim / "flowchart.csv")
    assert list(flow["source"].unique()) == ["sql", "python"]
    assert len(flow) == 4 + len(steps)
    assert flow["n_episodes"].iloc[-1] == len(out)


def test_steps_can_be_rerun_from_checkpoints(run_cfg):
    reset_derivation(run_cfg)
    for run in STEPS.values():
        run(run_cfg)
    first = pd.read_csv(run_cfg["paths"]["interim_dir"] / "episode_exposures.csv")
    STEPS["exposures"](run_cfg)
    pd.testing.assert_frame_equal(first, pd.read_csv(run_cfg["paths"]["interim_dir"] / "episode_exposures.csv"))


def test_prophylaxis_period_off_runs_the_previous_analysis(run_cfg):
    """enabled: false puts prophylaxis back in the full-cohort models and drops Table S4."""
    run_cfg["logistic_regression"]["prophylaxis_period"]["enabled"] = False
    reset_derivation(run_cfg)
    for run in STEPS.values():
        run(run_cfg)
    interim, export = run_cfg["paths"]["interim_dir"], run_cfg["paths"]["export_dir"]
    terms = pd.read_csv(interim / "model_terms.csv")
    assert set(terms["model"]) - {"sens_no_other_site", "sens_ethnicity_desc_missing"} == {"primary", "first_episode"}
    assert "prophylaxis_group" in set(terms.loc[terms["model"] == "primary", "variable"])
    assert "prophylaxis_period" not in set(pd.read_csv(interim / "model_diagnostics.csv")["model"])
    assert not (export / "table_s4_prophylaxis.csv").exists()
    t2 = pd.read_csv(export / "table2.csv", dtype=str, keep_default_na=False)
    assert t2["Variable"].str.startswith("Perioperative prophylaxis").any()
