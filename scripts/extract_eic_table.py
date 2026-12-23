#!/usr/bin/env python3
"""Extract an IRS Earned Income Credit (EIC) Table into tests/official/fixtures/eitc_table_<year>.json.

Usage: extract_eic_table.py [YEAR ...] (default: every year in YEARS).

Parses each official PDF listed for the year in YEARS with pdftotext -layout,
parses every asterisk footnote, verifies continuous $50 brackets from [1, 50)
to the last row, and, when a year has two official PDFs, asserts that every
cell and footnote agrees across them.
"""

import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / "lawtext" / "manifest.json"

# (manifest id, first page, last page) of each official PDF holding the table.
# 2026: only Pub 596 is final; the 2026 Form 1040 instructions are a draft.
YEARS = {
    2024: [("irs_i1040gi_2024", 46, 56), ("irs_p596_2024", 28, 38)],
    2025: [("irs_i1040gi_2025", 49, 60), ("irs_p596_2025", 29, 40)],
    2026: [("irs_p596_2026", 28, 39)],
}

COLUMNS = [
    "single_0", "single_1", "single_2", "single_3",
    "mfj_0", "mfj_1", "mfj_2", "mfj_3",
]

ROW_TOKEN_RE = re.compile(r"^\d{1,3}(?:,\d{3})*$")
ROW_PAIR_RE = re.compile(
    r"(\d{1,3}(?:,\d{3})*)\s+(\d{1,3}(?:,\d{3})*)"
    r"(?:\s+([\d,]+\b|\*{1,3})){8}"
)
CELL_LINE_RE = re.compile(
    r"(\d{1,3}(?:,\d{3})*)\s+(\d{1,3}(?:,\d{3})*)\s+"
    + r"\s+".join([r"(\d{1,3}(?:,\d{3})*|\*{1,3})"] * 8)
)
FOOTNOTE_RE = re.compile(
    r"(\*{1,3})\s+If the amount you are looking up from the worksheet is "
    r"at least \$([\d,]+) but less than \$([\d,]+), and you have "
    r"(no|one|two|three) qualifying child(?:ren)? who ha(?:s|ve) "
    r"(?:a )?valid SSNs?, your credit is \$(\d+)\.\s+"
    r"If the amount you are looking up from the worksheet is \$([\d,]+) or more, "
    r"and you have (no|one|two|three) qualifying child(?:ren)? who ha(?:s|ve) "
    r"(?:a )?valid SSNs?, you can[’']t take the credit\."
)
WORD_TO_NUM = {"no": 0, "one": 1, "two": 2, "three": 3}


def to_int(tok):
    return int(tok.replace(",", ""))


def extract_table_from_pdf(pdf_path, start_page, end_page):
    proc = subprocess.run(
        ["pdftotext", "-f", str(start_page), "-l", str(end_page), "-layout", str(pdf_path), "-"],
        capture_output=True, text=True, check=True,
    )
    pages = proc.stdout.split("\f")
    rows = {}
    footnotes = []
    # Map (at_least, but_less_than, col_name) -> footnote dict
    star_cells = []

    for offset, page_text in enumerate(pages):
        page_num = start_page + offset
        if not page_text.strip():
            continue

        # Parse footnotes on this page (after the star marker line)
        page_fn = {}
        flat_text = " ".join(page_text.split())
        for m in FOOTNOTE_RE.finditer(flat_text):
            marker = m.group(1)
            fn_low = to_int(m.group(2))
            fn_split = to_int(m.group(3))
            kids = WORD_TO_NUM[m.group(4)]
            credit = int(m.group(5))
            or_more = to_int(m.group(6))
            if fn_split != or_more:
                raise ValueError(f"{pdf_path.name} p.{page_num} {marker}: split mismatch {fn_split} vs {or_more}")
            if marker in page_fn:
                raise ValueError(f"{pdf_path.name} p.{page_num}: duplicate footnote marker {marker}")
            page_fn[marker] = {
                "marker": marker,
                "page": page_num,
                "at_least": fn_low,
                "split_at": fn_split,
                "children": kids,
                "credit_below_split": credit,
                "credit_at_or_above_split": 0,
            }

        used_markers = set()
        for line in page_text.splitlines():
            # Skip example / prose lines
            matches = list(CELL_LINE_RE.finditer(line))
            for m in matches:
                low = to_int(m.group(1))
                high = to_int(m.group(2))
                # Sanity check: valid IRS EIC bracket width is 50 (or 49 for first row 1..50)
                if not ((low == 1 and high == 50) or (high - low == 50 and low % 50 == 0)):
                    continue
                raw_vals = [m.group(i) for i in range(3, 11)]
                vals = []
                for col_idx, tok in enumerate(raw_vals):
                    if tok.startswith("*"):
                        if tok not in page_fn:
                            raise ValueError(f"{pdf_path.name} p.{page_num}: missing footnote {tok} for [{low}, {high})")
                        fn = page_fn[tok]
                        col_name = COLUMNS[col_idx]
                        if fn["at_least"] != low:
                            raise ValueError(f"{pdf_path.name} p.{page_num}: footnote {tok} low {fn['at_least']} != row {low}")
                        if int(col_name.split("_")[1]) != fn["children"]:
                            raise ValueError(f"{pdf_path.name} p.{page_num}: footnote {tok} children mismatch for {col_name}")
                        used_markers.add(tok)
                        entry = {
                            "at_least": low,
                            "split_at": fn["split_at"],
                            "but_less_than": high,
                            "column": col_name,
                            "credit_below_split": fn["credit_below_split"],
                            "credit_at_or_above_split": 0,
                            "marker": tok,
                            "page": page_num,
                        }
                        star_cells.append(entry)
                        footnotes.append(entry)
                        vals.append(None)
                    else:
                        vals.append(to_int(tok))
                if low in rows:
                    raise ValueError(f"{pdf_path.name} p.{page_num}: duplicate row {low}")
                rows[low] = {"at_least": low, "but_less_than": high, "values": dict(zip(COLUMNS, vals))}

        unused = set(page_fn.keys()) - used_markers
        if unused:
            raise ValueError(f"{pdf_path.name} p.{page_num}: unused footnote markers {unused}")

    expected_lows = [1] + list(range(50, max(rows) + 50, 50))
    actual_lows = sorted(rows.keys())
    if actual_lows != expected_lows:
        missing = sorted(set(expected_lows) - set(actual_lows))
        extra = sorted(set(actual_lows) - set(expected_lows))
        raise ValueError(f"{pdf_path.name}: bracket mismatch; missing={missing[:10]} (total {len(missing)}), extra={extra[:10]}")

    ordered_rows = [rows[k] for k in expected_lows]
    footnotes.sort(key=lambda x: (x["at_least"], x["column"]))
    return ordered_rows, footnotes


def extract_year(year, by_id):
    tables = []
    for source_id, first, last in YEARS[year]:
        meta = by_id[source_id]
        tables.append((meta, first, last, *extract_table_from_pdf(ROOT / "lawtext" / meta["path"], first, last)))
    (meta0, _, _, rows0, fn0) = tables[0]
    fn_key = lambda x: (x["at_least"], x["split_at"], x["but_less_than"], x["column"], x["credit_below_split"], x["credit_at_or_above_split"])
    for meta, _, _, rows, fn in tables[1:]:
        if rows != rows0:
            diffs = [(a, b) for a, b in zip(rows0, rows) if a != b]
            raise ValueError(f"{meta0['id']} vs {meta['id']}: {len(diffs) or 'row count'} row diffs; first={diffs[:1]}")
        if [fn_key(f) for f in fn] != [fn_key(f) for f in fn0]:
            raise ValueError(f"Footnote mismatch between {meta0['id']} and {meta['id']}")

    out_rows = [[r["at_least"], r["but_less_than"], *[r["values"][c] for c in COLUMNS]] for r in rows0]
    out_footnotes = []
    for i, f in enumerate(fn0):
        entry = {k: f[k] for k in ("at_least", "split_at", "but_less_than", "column",
                                   "credit_below_split", "credit_at_or_above_split")}
        for meta, _, _, _, fn in tables:
            entry[meta["id"].split("_")[1] + "_page"] = fn[i]["page"]
        out_footnotes.append(entry)

    total_standard_cells = len(out_rows) * len(COLUMNS) - len(out_footnotes)
    total_expanded_cells = total_standard_cells + 2 * len(out_footnotes)
    names = [Path(m["path"]).name for m, *_ in tables]
    doc = {
        "tax_year": year,
        "title": f"{year} IRS Earned Income Credit (EIC) Table",
        "statute": "26 U.S.C. § 32(f)",
        "sources": [
            {"id": m["id"], "title": m["title"], "url": m["url"], "download_date": m["download_date"],
             "sha256": m["sha256"], "pages": f"{first}-{last}"}
            for m, first, last, *_ in tables
        ],
        "cross_check": (f"All rows, cells, and asterisk footnotes verified identical between {names[0]} and {names[1]}"
                        if len(names) > 1 else f"Single official source ({names[0]}); no second final IRS PDF"),
        "columns": COLUMNS,
        "row_count": len(out_rows),
        "footnote_split_count": len(out_footnotes),
        "total_table_cells": len(out_rows) * len(COLUMNS),
        "total_expanded_cells": total_expanded_cells,
        "footnote_splits": out_footnotes,
        "rows": out_rows,
    }
    out_path = ROOT / "tests" / "official" / "fixtures" / f"eitc_table_{year}.json"
    out_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {out_path}: {len(out_rows)} rows ([1, 50) .. [{out_rows[-1][0]}, {out_rows[-1][1]})), "
          f"{len(out_footnotes)} footnote splits, {total_expanded_cells} expanded cells; {doc['cross_check']}")


def main():
    import sys
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    by_id = {s["id"]: s for s in manifest["sources"]}
    for year in [int(a) for a in sys.argv[1:]] or sorted(YEARS):
        extract_year(year, by_id)


if __name__ == "__main__":
    main()
