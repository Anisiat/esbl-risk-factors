"""Apply the 2026-11-30 changes to the SDE copy of the code (instead of typing them by hand).

Changes (analysis plan decision 37 and two display labels):
  1. config.yaml   screening.uncoded_sites (uncoded screens and unspecified swabs excluded)
  2. config.yaml   site words: penis/glans/bartholin -> genital; device/stent -> tips_devices;
                   leg/thigh/tibia/arm/hip/wrist/buttock -> wound
  3. config.yaml   labels: 'Genital' (was missing or 'Genital (vaginal)'); 'No recorded prophylaxis'
  4. eligibility.py  exclude_screening_samples applies the new rule
  5. steps.py      flowchart label; export.py  definitions-table row

Usage, from the project folder:
    python scripts/sde_patch_2026_11_30.py            # check only: says what it would change
    python scripts/sde_patch_2026_11_30.py --apply    # make the changes (backups: *.bak_2026_11_30)

Each change finds the old lines (leading/trailing spaces ignored) and replaces them. A change
already made is skipped, so running it twice is safe. If any old text is not found exactly once,
NOTHING is written and the script says which change to type by hand (typing sheet section 14).
"""
from __future__ import annotations

import argparse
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
    ("config.yaml", "genital site words", r"\bpenis\b|\bglans\b|\bbartholin\b", [(
        [r"    - {label: genital, pattern: '\bvagina\b|\bvaginal\b|\bhvs\b|\blvs\b|\bvulva\b|\bvulval\b|\bpenile\b|\biucd\b|\bintrauterine\b'}"],
        [r"    - {label: genital, pattern: '\bvagina\b|\bvaginal\b|\bhvs\b|\blvs\b|\bvulva\b|\bvulval\b|\bpenile\b|\biucd\b|\bintrauterine\b|\bpenis\b|\bglans\b|\bbartholin\b'}"],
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
    if not any(r.lstrip().startswith("will change") for r in report):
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
        if text == path.read_text():
            continue
        shutil.copy2(path, path.with_name(path.name + BACKUP_SUFFIX))
        path.write_text(text)
        print(f"  written {path.relative_to(args.root)} (backup {path.name + BACKUP_SUFFIX})")
    print("\nDone: config.yaml parses and the Python files compile. Now run: python scripts/run_all.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
