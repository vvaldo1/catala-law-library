#!/usr/bin/env python3
"""Activity log helper: add | check | archive. Time stamps come only from the system `date` command."""
import argparse
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

LOG = "ACTIVITY_LOG.md"
MAX_HOURS = 24
MAX_LINES = 300
FIELDS = ["What", "Files", "Commands", "Result", "Decision", "Next"]
STAMP_RE = re.compile(r"^### (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) \S+ \(UTC([+-]\d{4})\)$", re.M)


def template(last_log="(none: first log)"):
    return f"""# Activity Log

Live log of work on the Catala Law Library. Write entries only with
`python3 scripts/activitylog.py add`; time stamps come from the system clock.
Run `python3 scripts/activitylog.py check` at the start of each session and
archive when it says so.

## Carry-over

- Where the last log ended: {last_log}
- Current task: (fill in)
- Open problems: (fill in)
- Next step: (fill in)

## Entries
"""


def system_stamp():
    out = subprocess.run(["date", "+%Y-%m-%d %H:%M:%S %Z (UTC%z)"],
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


def stamps(text):
    return [datetime.strptime(f"{dt} {off}", "%Y-%m-%d %H:%M:%S %z")
            for dt, off in STAMP_RE.findall(text)]


def cmd_add(log, args):
    if not log.exists():
        log.write_text(template())
    lines = [f"\n### {system_stamp()}\n"]
    for f in FIELDS:
        value = " ".join(getattr(args, f.lower()).split())
        lines.append(f"- {f}: {value}")
    with log.open("a") as fh:
        fh.write("\n".join(lines) + "\n")
    print(lines[0].strip())


def cmd_check(log, _args):
    text = log.read_text() if log.exists() else ""
    found = stamps(text)
    n_lines = len(text.splitlines())
    hours = (time.time() - found[0].timestamp()) / 3600 if found else 0.0
    reasons = []
    if found and hours >= MAX_HOURS:
        reasons.append(f"{hours:.1f} h since first entry")
    if n_lines > MAX_LINES:
        reasons.append(f"{n_lines} lines")
    print(f"Entries: {len(found)}")
    print(f"Lines: {n_lines}")
    print(f"Hours since first entry: {hours:.1f}")
    print(f"Archive due: yes ({', '.join(reasons)})" if reasons else "Archive due: no")


def cmd_archive(log, _args):
    found = stamps(log.read_text()) if log.exists() else []
    if not found:
        sys.exit("No entries to archive.")
    base = f"ACTIVITY_LOG_{found[0]:%Y-%m-%d}_to_{found[-1]:%Y-%m-%d}"
    archive_dir = log.parent / "archive"
    archive_dir.mkdir(exist_ok=True)
    target, n = archive_dir / f"{base}.md", 1
    while target.exists():
        n += 1
        target = archive_dir / f"{base}_{n}.md"
    log.rename(target)
    log.write_text(template(f"archive/{target.name}"))
    print(f"Archived to archive/{target.name}; fill in the carry-over in {LOG}.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    for f in FIELDS:
        a.add_argument(f"--{f.lower()}", required=True)
    sub.add_parser("check")
    sub.add_parser("archive")
    args = p.parse_args()
    {"add": cmd_add, "check": cmd_check, "archive": cmd_archive}[args.cmd](args.root / LOG, args)


if __name__ == "__main__":
    main()
