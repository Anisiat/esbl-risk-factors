"""Write a self-contained SDE patch script from the git diff between two commits.

The patch script carries every changed hunk as (old lines, new lines) and applies them to
the SDE copy of the code, all or nothing, like ``sde_patch_2026_11_30.py``. Use it when a
change is too long to type and the SDE copy cannot be replaced by a new bundle.

    python scripts/make_sde_patch.py <base> <head> scripts/sde_patch_<name>.py [--paths config.yaml src scripts]

Only ``--paths`` are included (default: config.yaml, src, scripts); tests and docs are not
needed in the SDE. A new file is embedded whole. A deleted file is refused.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

RUNTIME = r'''

def find_block(lines, old):
    """Start indices where ``old`` occurs as consecutive lines (each compared stripped)."""
    want = [o.strip() for o in old]
    got = [line.strip() for line in lines]
    n = len(want)
    return [i for i in range(len(got) - n + 1) if got[i:i + n] == want]


def plan(root):
    """Apply every hunk in memory. Returns (new file contents, report lines, failures)."""
    texts, report, failures = {}, [], []
    for rel, name, old, new in HUNKS:
        path = root / rel
        if not path.exists():
            failures.append(f"{rel}: file not found ({name})")
            continue
        lines = texts.setdefault(path, path.read_text().splitlines())
        n_old, n_new = len(find_block(lines, old)), len(find_block(lines, new))
        # An insertion's old lines (context only) also occur inside its new lines.
        if n_new == 1 and (n_old == 0 or len(new) > len(old)):
            report.append(f"  already done   {rel}: {name}")
        elif n_old == 1:
            i = find_block(lines, old)[0]
            lines[i:i + len(old)] = new
            report.append(f"  will change    {rel}: {name}")
        else:
            failures.append(f"{rel}: {name}: old text found {n_old} times, new text {n_new} times "
                            "(need old exactly once). Show me this file's text around that place.")
    for rel, content in NEW_FILES.items():
        path = root / rel
        if path.exists() and path.read_text() == content:
            report.append(f"  already done   {rel}: new file")
        else:
            texts[path] = content.splitlines()
            report.append(f"  will {'replace' if path.exists() else 'create '}   {rel}: new file")
    return texts, report, failures


def main():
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

    import yaml
    new_texts = {path: "\n".join(lines) + "\n" for path, lines in texts.items()}
    try:                      # check everything BEFORE writing anything
        for path, text in new_texts.items():
            if path.suffix == ".py":
                compile(text, str(path), "exec")
            elif path.suffix in (".yaml", ".yml"):
                yaml.safe_load(text)
    except Exception as err:  # noqa: BLE001 - report any parse problem and stop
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
    print("\nDone: the config parses and the Python files compile. Check again without --apply: "
          "it should say 'All changes are already in place'.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def parse_hunks(diff: str) -> list[tuple[str, str, list[str], list[str]]]:
    """(file, name, old lines, new lines) for each hunk of a unified diff of modified files."""
    hunks, rel, cur = [], None, None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            rel = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@"):
            where = line.split("@@")[2].strip()
            start = line.split()[2].lstrip("+").split(",")[0]
            cur = (rel, f"near line {start}" + (f" ({where[:50]})" if where else ""), [], [])
            hunks.append(cur)
        elif cur is not None and line[:1] in (" ", "-", "+") and not line.startswith(("--- ", "+++ ")):
            if line[0] in (" ", "-"):
                cur[2].append(line[1:])
            if line[0] in (" ", "+"):
                cur[3].append(line[1:])
    return hunks


def build(base: str, head: str, paths: list[str], name: str, suffix: str) -> str:
    """The text of the patch script for ``base..head`` restricted to ``paths``."""
    status = [line.split("\t") for line in git("diff", "--name-status", base, head, "--", *paths).splitlines()]
    deleted = [f for s, *f in status if s.startswith(("D", "R"))]
    if deleted:
        raise SystemExit(f"make_sde_patch: deleted or renamed files are not supported: {deleted}")
    added = [f[0] for s, *f in status if s == "A"]
    modified = [f[0] for s, *f in status if s == "M"]
    hunks = parse_hunks(git("diff", "-U3", base, head, "--", *modified)) if modified else []
    new_files = {f: git("show", f"{head}:{f}") for f in added}
    if not hunks and not new_files:
        raise SystemExit("make_sde_patch: no changes in those paths")
    files = sorted({h[0] for h in hunks} | set(new_files))
    lines = [f'"""SDE patch: changes from commit {git("rev-parse", "--short", base).strip()} to '
             f'{git("rev-parse", "--short", head).strip()} (generated by scripts/make_sde_patch.py).',
             "",
             "Files: " + ", ".join(files),
             "",
             "From the project folder (or scripts/):",
             f"    python {name}            # check only: says what it would change",
             f"    python {name} --apply    # make the changes (backups: *{suffix})",
             "",
             "Each hunk finds its old lines (leading/trailing spaces ignored) and replaces them. A hunk",
             "already applied is skipped, so running it twice is safe. If any hunk is not found exactly",
             "once, NOTHING is written and the script says which one.",
             '"""',
             "import argparse", "import shutil", "import sys", "from pathlib import Path", "",
             f'BACKUP_SUFFIX = "{suffix}"', "",
             "HUNKS = ["]
    for rel, name, old, new in hunks:
        lines.append(f"    ({rel!r}, {name!r},\n     {old!r},\n     {new!r}),")
    lines.append("]")
    lines.append("")
    lines.append("NEW_FILES = {")
    for rel, content in new_files.items():
        lines.append(f"    {rel!r}: {content!r},")
    lines.append("}")
    return "\n".join(lines) + RUNTIME


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base")
    parser.add_argument("head")
    parser.add_argument("out", type=Path)
    parser.add_argument("--paths", nargs="+", default=["config.yaml", "src", "scripts"])
    args = parser.parse_args()
    suffix = ".bak_" + args.out.stem.replace("sde_patch_", "")
    text = build(args.base, args.head, args.paths, args.out.name, suffix)
    compile(text, str(args.out), "exec")
    args.out.write_text(text)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
