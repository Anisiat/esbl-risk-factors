"""Apply the 2026-11-30 changes to the SDE copy of the code (instead of typing them by hand).

Changes (analysis plan decision 37 and two display labels):
  1. config.yaml   screening.uncoded_sites (uncoded screens and unspecified swabs excluded)
  2. config.yaml   site words: penis/glans/bartholin -> genital; device/stent -> tips_devices;
                   leg/thigh/tibia/arm/hip/wrist/buttock -> wound
  3. config.yaml   labels: 'Genital' (was missing or 'Genital (vaginal)'); 'No recorded prophylaxis'
  4. eligibility.py  exclude_screening_samples applies the new rule
  5. steps.py      flowchart label; export.py  definitions-table row
  6. NEW FILE scripts/check_prophylaxis_capture.py  (prophylaxis capture checks, todo section 2);
                   run it after run_all.py: python scripts/check_prophylaxis_capture.py

Usage, from the project folder:
    python scripts/sde_patch_2026_11_30.py            # check only: says what it would change
    python scripts/sde_patch_2026_11_30.py --apply    # make the changes (backups: *.bak_2026_11_30)

Each change finds the old lines (leading/trailing spaces ignored) and replaces them. A change
already made is skipped, so running it twice is safe. If any old text is not found exactly once,
NOTHING is written and the script says which change to type by hand (typing sheet section 14).
The genital site words are added to whatever genital line exists (spacing, word order and
a trailing comment may differ); only missing words are added.
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

BACKUP_SUFFIX = ".bak_2026_11_30"

# (file, name, marker, [(old lines, new lines), ...])
# marker: text whose presence means the change is already made.
# Alternatives are tried in order; the first whose old lines occur exactly once is used.
EDITS = [
    ("config.yaml", "screening.uncoded_sites", "uncoded_sites:", [(
        ["    rectal_sites: [rectal swab, rectum, rectal]"],
        ["    rectal_sites: [rectal swab, rectum, rectal]",
         "    # CHANGE vs manuscript (decided 2026-11-30): a sample with NO culture code (its lab test has",
         "    # only susceptibility rows, so no culture order or culture type) whose site is a carriage-screen",
         "    # site or too vague to classify is excluded too. Exact site match; a missing site counts as 'none'.",
         "    # Coded samples with these sites (e.g. a groin wound swab) are kept.",
         "    uncoded_sites: [recs, groin, perineum, perineal swab, nose, nose swab, nostril, throat, throat swab, swab, none]"],
    )]),
    ("config.yaml", "device/stent line + limb words for wound", r"\bleg\b|\bthigh\b", [(
        [r"    - {label: wound, pattern: '\babdomen\b|\babdominal\b|\bback\b|\bneck\b|\bchest\b|\bbreast\b|\btoe\b|\bfoot\b|\bshin\b|\bsacral\b|\bsacrum\b|\bumbilicus\b|\bumbilical\b|\bstoma\b'}"],
        [r"    - {label: tips_devices, pattern: '\bdevice\b|\bstent\b'}   # after genital, so an IUCD stays genital",
         r"    - {label: wound, pattern: '\babdomen\b|\babdominal\b|\bback\b|\bneck\b|\bchest\b|\bbreast\b|\btoe\b|\bfoot\b|\bshin\b|\bsacral\b|\bsacrum\b|\bumbilicus\b|\bumbilical\b|\bstoma\b|\bleg\b|\bthigh\b|\btibia\b|\barm\b|\bhip\b|\bwrist\b|\bbuttock\b'}"],
    )]),
    ("config.yaml", "label 'Genital'", "genital: Genital\n", [
        (["    genital: Genital (vaginal)"], ["    genital: Genital"]),
        (["    drain: Drain"], ["    drain: Drain", "    genital: Genital"]),   # label line missing
    ]),
    ("config.yaml", "label 'No recorded prophylaxis'", "No recorded prophylaxis", [(
        ["    no_prophylaxis: No prophylaxis"],
        ["    no_prophylaxis: No recorded prophylaxis"],
    )]),
    ("src/esbl_rf/eligibility.py", "docstring note", "decided 2026-11-30): a sample with no culture code", [(
        ["    manuscript's ``split_microbiology_screens``; the code and site lists moved to config."],
        ["    manuscript's ``split_microbiology_screens``; the code and site lists moved to config.",
         "",
         "    CHANGE vs manuscript (decided 2026-11-30): a sample with no culture code whose site",
         "    is in ``uncoded_sites`` (screen sites such as groin, or vague ones such as 'swab';",
         "    a missing site counts as 'none') is also excluded, as a screen or unspecified sample."],
    )]),
    ("src/esbl_rf/eligibility.py", "uncoded screen rule", "is_uncoded_screen =", [(
        ['    is_screen = (norm(cols["culture_code"]).isin([c.lower() for c in screening["culture_codes"]])',
         '                 | norm(cols["site"]).isin([s.lower() for s in screening["rectal_sites"]])).fillna(False).astype(bool)',
         '    log.info("exclude_screening_samples: %d of %d samples are screens", int(is_screen.sum()), len(samples))',
         '    return samples[~is_screen].copy()'],
        ['    code, site = norm(cols["culture_code"]), norm(cols["site"])',
         '    is_screen = (code.isin([c.lower() for c in screening["culture_codes"]])',
         '                 | site.isin([s.lower() for s in screening["rectal_sites"]])).fillna(False).astype(bool)',
         '    uncoded = code.isna() | code.isin(["", "none"])',
         '    vague_site = site.fillna("none").replace("", "none").isin([s.lower() for s in screening["uncoded_sites"]])',
         '    is_uncoded_screen = (uncoded & vague_site & ~is_screen).fillna(False).astype(bool)',
         '    log.info("exclude_screening_samples: %d of %d samples are screens by code or rectal site; "',
         '             "%d more have no culture code and a screen or unspecified site",',
         '             int(is_screen.sum()), len(samples), int(is_uncoded_screen.sum()))',
         '    return samples[~(is_screen | is_uncoded_screen)].copy()'],
    )]),
    ("src/esbl_rf/steps.py", "flowchart label", "screens and unspecified swabs excluded", [(
        ['    record_step(cfg, "non-screening samples", samples)'],
        ['    record_step(cfg, "non-screening samples (screens and unspecified swabs excluded)", samples)'],
    )]),
    ("src/esbl_rf/export.py", "definitions-table row", "Screening or unspecified samples excluded", [(
        ['         f"Culture codes {_join(se[\'screening\'][\'culture_codes\'])}; sites {_join(se[\'screening\'][\'rectal_sites\'])}"),'],
        ['         f"Culture codes {_join(se[\'screening\'][\'culture_codes\'])}; sites {_join(se[\'screening\'][\'rectal_sites\'])}"),',
         '        ("Samples", "Screening or unspecified samples excluded",',
         '         "No culture code and site " + _join(se[\'screening\'][\'uncoded_sites\'])),'],
    )]),
]


# Word lists added to ONE existing pattern line, whatever else that line holds (a typed line may
# differ slightly in spacing or keep an old comment). (file, name, line-start regex, words): exactly
# one line must match the regex at its start; missing words go before the quote that closes its
# pattern (the last ' followed by }).
WORD_EDITS = [
    ("config.yaml", "genital site words", r"-\s*\{\s*label:\s*genital\s*,\s*pattern:\s*'",
     ["vagina", "vaginal", "hvs", "lvs", "vulva", "vulval", "penile", "iucd", "intrauterine",
      "penis", "glans", "bartholin"]),
]
# New files: written if absent; replaced (with a backup) if different.
NEW_FILES = {
    "scripts/check_prophylaxis_capture.py": r'''"""Is perioperative prophylaxis captured? Aggregate checks for the SDE (todo section 2).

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
    return "\n".join(out)


def main() -> int:
    pd.set_option("display.width", 200)
    print(run_checks(load_config(ROOT / "config.yaml")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
''',
}


def find_block(lines: list[str], old: list[str]) -> list[int]:
    """Start indices where ``old`` occurs as consecutive lines (each compared stripped)."""
    want = [o.strip() for o in old]
    got = [line.strip() for line in lines]
    n = len(want)
    return [i for i in range(len(got) - n + 1) if got[i:i + n] == want]


def plan(root: Path) -> tuple[dict[Path, list[str]], list[str], list[str]]:
    """Apply every edit in memory. Returns (new file contents, report lines, failures)."""
    texts: dict[Path, list[str]] = {}
    report, failures = [], []
    for rel, name, start, words in WORD_EDITS:
        path = root / rel
        if not path.exists():
            failures.append(f"{rel}: file not found ({name})")
            continue
        lines = texts.setdefault(path, path.read_text().splitlines())
        hits = [i for i, line in enumerate(lines) if re.match(start, line.strip())]
        close = re.search(r"'\s*\}[^']*$", lines[hits[0]]) if len(hits) == 1 else None
        if close is None:
            failures.append(f"{rel}: {name}: found {len(hits)} matching line(s) (need exactly 1, with the "
                            f"pattern closed by a quote and }}). Type this change by hand (typing sheet section 14).")
            continue
        line = lines[hits[0]]
        missing = [w for w in words if rf"\b{w}\b" not in line]
        if not missing:
            report.append(f"  already done   {rel}: {name}")
            continue
        end = close.start()
        lines[hits[0]] = line[:end] + "".join(rf"|\b{w}\b" for w in missing) + line[end:]
        report.append(f"  will change    {rel}: {name} (adds {', '.join(missing)})")
    for rel, name, marker, alternatives in EDITS:
        path = root / rel
        if not path.exists():
            failures.append(f"{rel}: file not found ({name})")
            continue
        lines = texts.setdefault(path, path.read_text().splitlines())
        if marker in "\n".join(lines) + "\n":
            report.append(f"  already done   {rel}: {name}")
            continue
        for old, new in alternatives:
            hits = find_block(lines, old)
            if len(hits) == 1:
                i = hits[0]
                lines[i:i + len(old)] = new
                report.append(f"  will change    {rel}: {name}")
                break
        else:
            counts = [len(find_block(lines, old)) for old, _ in alternatives]
            failures.append(f"{rel}: {name}: old lines found {counts} times (need exactly 1). "
                            f"Type this change by hand (typing sheet section 14).")
    for rel, content in NEW_FILES.items():
        path = root / rel
        if path.exists() and path.read_text() == content:
            report.append(f"  already done   {rel}: new file")
        else:
            texts[path] = content.splitlines()
            report.append(f"  will {'replace' if path.exists() else 'create '}   {rel}: new file")
    return texts, report, failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="write the changes (default: check only)")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1],
                        help="project folder (default: the folder above scripts/)")
    args = parser.parse_args()

    texts, report, failures = plan(args.root)
    print(f"Project folder: {args.root}")
    print("\n".join(report))
    if failures:
        print("\nNOT APPLIED. Nothing was written. Problems:")
        print("\n".join(f"  - {f}" for f in failures))
        return 1
    if not any(r.lstrip().startswith("will ") for r in report):
        print("\nAll changes are already in place.")
        return 0
    if not args.apply:
        print("\nCheck only. Run again with --apply to make these changes.")
        return 0

    # Check the new contents BEFORE writing: the config parses and the Python files compile.
    import yaml
    new_texts = {path: "\n".join(lines) + "\n" for path, lines in texts.items()}
    try:
        for path, text in new_texts.items():
            if path.suffix == ".py":
                compile(text, str(path), "exec")
            else:
                cfg = yaml.safe_load(text)
                if "uncoded_sites" not in cfg["sample_eligibility"]["screening"]:
                    raise ValueError("uncoded_sites missing under sample_eligibility.screening")
    except Exception as err:   # noqa: BLE001 - report any parse problem and stop
        print(f"\nNOT APPLIED. Nothing was written. The patched {path.name} would not load: {err}")
        return 1

    for path, text in new_texts.items():
        if path.exists() and text == path.read_text():
            continue
        note = "new file"
        if path.exists():
            shutil.copy2(path, path.with_name(path.name + BACKUP_SUFFIX))
            note = f"backup {path.name + BACKUP_SUFFIX}"
        path.write_text(text)
        print(f"  written {path.relative_to(args.root)} ({note})")
    print("\nDone: config.yaml parses and the Python files compile. Now run:\n"
          "  python scripts/run_all.py\n  python scripts/check_prophylaxis_capture.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
