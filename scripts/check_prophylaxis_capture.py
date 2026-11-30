"""Is perioperative prophylaxis captured? Aggregate checks for the SDE (todo section 2).

Table 6 (added 2026-11-30) shows the quarters around ``prophylaxis_period.start``, to check
the cut-off date of the prophylaxis model.

"No recorded prophylaxis" is very common, and every prophylaxis group looks protective
against cefuroxime. The pharmacy table holds ward administration records (it excludes
ICU and probably theatre), so doses given in theatre may be missing. These tables show
where capture looks incomplete. All tables are aggregate; counts 1-4 are shown as <5.

Population: the surgeries attributed to the analysed infection episodes (one row per
surgery_event_id). Antibiotic data exist only for infection spells, and surgery_abx.csv
holds doses from admission to 1 h after surgery stop.

Run after ``python scripts/run_all.py`` (needs the episode_clinical checkpoint):
    python scripts/check_prophylaxis_capture.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from esbl_rf.antibiotics import filter_antibiotics  # noqa: E402
from esbl_rf.config import load_config  # noqa: E402
from esbl_rf.io import read_checkpoint, read_raw  # noqa: E402
from esbl_rf.steps import CLINICAL, EPISODE_DATES  # noqa: E402

EVENT = "surgery_event_id"
TIMING_BINS = [-24, -6, -2, -1, 0, 1, 2, 6, 24]   # hours from surgery start


def count_text(n: float, threshold: int) -> str:
    """A count as text, with 1 to threshold - 1 shown as <threshold."""
    return f"<{threshold}" if 1 <= n < threshold else str(int(n))


def share_table(df: pd.DataFrame, by: str, flag: str, threshold: int) -> pd.DataFrame:
    """Per level of ``by``: number of surgeries, number flagged and % flagged (blank if small)."""
    g = df.groupby(by, dropna=False)[flag].agg(n="size", k="sum")
    pct = (100 * g["k"] / g["n"]).round(0)
    return pd.DataFrame({
        "surgeries": g["n"].map(lambda v: count_text(v, threshold)),
        flag: g["k"].map(lambda v: count_text(v, threshold)),
        "pct": pct.where((g["k"] >= threshold) & (g["n"] - g["k"] >= threshold)).map(
            lambda v: "" if pd.isna(v) else f"{v:.0f}%"),
    })


def load_surgeries(cfg: dict) -> pd.DataFrame:
    """One row per analysed surgery: specialty, year, times, spell and recorded prophylaxis."""
    ep = read_checkpoint(cfg, CLINICAL, date_cols=EPISODE_DATES)
    none = cfg["prophylaxis"]["group_labels"]["none"]
    cols = [EVENT, "subject", "spell_identifier", "tfc", "surgery_start_dt", "surgery_stop_dt",
            "discharge_date", "prophylaxis_group"]
    missing = [c for c in cols if c not in ep.columns]
    if missing:
        raise ValueError(f"check_prophylaxis_capture: episode_clinical is missing column(s) {missing}")
    surg = ep[cols].drop_duplicates(EVENT).copy()
    surg["no_recorded_prophylaxis"] = (surg["prophylaxis_group"] == none).astype(int)
    surg["year"] = surg["surgery_start_dt"].dt.year.astype("Int64")
    surg["tfc"] = surg["tfc"].fillna("(missing)")
    return surg


def first_iv_timing(surg: pd.DataFrame, sabx: pd.DataFrame, cfg: dict) -> pd.Series:
    """Hours from surgery start to the first IV antibacterial dose at or after start - 24 h."""
    ab, pr = cfg["antibiotics"], cfg["prophylaxis"]
    iv = sabx[sabx[ab["route_col"]].astype("string").str.strip().str.lower().isin(pr["iv_routes"])]
    iv = iv[iv[EVENT].isin(surg[EVENT])]
    hours = (iv[ab["time_col"]] - iv["surgery_start_ts"]).dt.total_seconds() / 3600
    return hours[hours >= TIMING_BINS[0]].groupby(iv[EVENT]).min()


def run_checks(cfg: dict) -> str:
    """All five tables as one text block (aggregate only)."""
    out: list[str] = []
    show = lambda *parts: out.append(" ".join(str(p) for p in parts))  # noqa: E731
    thr, ab, pr = cfg["suppression_threshold"], cfg["antibiotics"], cfg["prophylaxis"]
    route, time = ab["route_col"], ab["time_col"]

    surg = load_surgeries(cfg)
    sabx = filter_antibiotics(read_raw(cfg, "surgery_abx", date_cols=[time, "surgery_start_ts", "surgery_stop_ts"],
                                       text_cols=[EVENT]), cfg)
    admin = filter_antibiotics(read_raw(cfg, "abx_administrations", date_cols=[time]), cfg)
    show(f"Analysed surgeries: {len(surg)}; with no recorded prophylaxis: "
          f"{count_text(surg['no_recorded_prophylaxis'].sum(), thr)}\n")

    show("1. No recorded prophylaxis by specialty (whole specialties near 0% or 100% suggest a capture problem)")
    show(share_table(surg, "tfc", "no_recorded_prophylaxis", thr).to_string(), "\n")

    show("2. No recorded prophylaxis by year of surgery")
    show(share_table(surg, "year", "no_recorded_prophylaxis", thr).to_string(), "\n")

    show("3. First IV antibacterial dose, hours from surgery start (real prophylaxis: a peak at -1 to 0).")
    show("   Data end 1 h after surgery stop, so 'none' = no IV dose from start - 24 h to stop + 1 h.")
    first = surg[EVENT].map(first_iv_timing(surg, sabx, cfg))
    labels = [f"[{a}, {b})" for a, b in zip(TIMING_BINS[:-1], TIMING_BINS[1:])]
    binned = pd.cut(first, TIMING_BINS + [float("inf")], right=False,
                    labels=labels + [f">= {TIMING_BINS[-1]}"]).astype("string").fillna("none")
    timing = binned.value_counts().reindex(labels + [f">= {TIMING_BINS[-1]}", "none"], fill_value=0)
    show(timing.map(lambda v: count_text(v, thr)).rename("surgeries").rename_axis("hours").to_string(), "\n")

    show("4. Routes of antibacterial doses in the prophylaxis window (only", pr["iv_routes"], "counts as IV)")
    in_win = sabx[(sabx["in_window"] == 1) & sabx[EVENT].isin(surg[EVENT])]
    routes = in_win[route].astype("string").str.strip().str.lower().fillna("(missing)").value_counts()
    show(routes.map(lambda v: count_text(v, thr)).rename("doses").to_string(), "\n")

    show("5. Surgeries with no recorded prophylaxis: any IV antibacterial LATER in the spell")
    show("   (after the window, up to discharge), by specialty")
    stop_after = pd.Timedelta(hours=pr["hours_after_stop"])
    none_surg = surg[surg["no_recorded_prophylaxis"] == 1]
    iv_admin = admin[admin[route].astype("string").str.strip().str.lower().isin(pr["iv_routes"])]
    later = none_surg[[EVENT, "subject", "spell_identifier", "surgery_stop_dt"]].merge(
        iv_admin[["subject", "spell_identifier", time]], on=["subject", "spell_identifier"], how="inner")
    later = later[later[time] > later["surgery_stop_dt"] + stop_after]
    none_surg = none_surg.assign(iv_later_in_spell=none_surg[EVENT].isin(later[EVENT]).astype(int))
    show(share_table(none_surg, "tfc", "iv_later_in_spell", thr).to_string(), "\n")

    start = pd.Timestamp(str(cfg["logistic_regression"]["prophylaxis_period"]["start"]))
    years = [start.year - 1, start.year]
    show(f"6. No recorded prophylaxis by quarter, {years[0]}-{years[1]} (is the cut-off {start.date()} right?)")
    near = surg[surg["year"].isin(years)].copy()
    near["quarter"] = near["surgery_start_dt"].dt.to_period("Q").astype(str)
    show(share_table(near, "quarter", "no_recorded_prophylaxis", thr).to_string(), "\n")
    return "\n".join(out)


def main() -> int:
    pd.set_option("display.width", 200)
    print(run_checks(load_config(ROOT / "config.yaml")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
