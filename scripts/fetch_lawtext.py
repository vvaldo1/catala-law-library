#!/usr/bin/env python3
"""Fetch official statute, regulation and public law text and IRS publications into lawtext/.

Every downloaded file is recorded with its source URL, system download date,
byte size, HTTP Content-Type, and SHA-256 hash in a sidecar .meta.json file
and in lawtext/manifest.json. Uses only the Python standard library.
"""

import argparse
import hashlib
import json
import subprocess
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAWTEXT_DIR = ROOT / "lawtext"
MANIFEST_PATH = LAWTEXT_DIR / "manifest.json"
USER_AGENT = "catala-law-library-fetcher/0.1 (official statute/IRS pull script)"

SOURCES = [
    {
        "id": "irs_f1040sse_2024",
        "title": "IRS 2024 Schedule SE (Form 1040) - Self-Employment Tax (line 7: 2024 social security wage base)",
        "period": "2024",
        "kind": "pdf",
        "url": "https://www.irs.gov/pub/irs-prior/f1040sse--2024.pdf",
        "path": "irs/2024/f1040sse--2024.pdf",
    },
    {
        "id": "irs_f1040sse_2025",
        "title": "IRS 2025 Schedule SE (Form 1040) - Self-Employment Tax (line 7: 2025 social security wage base)",
        "period": "2025",
        "kind": "pdf",
        "url": "https://www.irs.gov/pub/irs-prior/f1040sse--2025.pdf",
        "path": "irs/2025/f1040sse--2025.pdf",
    },
    {
        "id": "irs_f1040sse_2026",
        "title": "IRS 2026 Schedule SE (Form 1040) - Self-Employment Tax (line 7: 2026 social security wage base)",
        "period": "2026",
        "kind": "pdf",
        "url": "https://www.irs.gov/pub/irs-prior/f1040sse--2026.pdf",
        "path": "irs/2026/f1040sse--2026.pdf",
    },
    {
        "id": "irs_p596_2025",
        "title": "IRS Publication 596 (2025) - Earned Income Credit",
        "period": "2025",
        "kind": "pdf",
        "url": "https://www.irs.gov/pub/irs-prior/p596--2025.pdf",
        "path": "irs/2025/p596--2025.pdf",
    },
    {
        "id": "irs_p501_2025",
        "title": "IRS Publication 501 (2025) - Dependents, Standard Deduction, and Filing Information",
        "period": "2025",
        "kind": "pdf",
        "url": "https://www.irs.gov/pub/irs-prior/p501--2025.pdf",
        "path": "irs/2025/p501--2025.pdf",
    },
    {
        "id": "irs_p525_2025",
        "title": "IRS Publication 525 (2025) - Taxable and Nontaxable Income (disability pensions; gambling winnings)",
        "period": "2025",
        "kind": "pdf",
        "url": "https://www.irs.gov/pub/irs-prior/p525--2025.pdf",
        "path": "irs/2025/p525--2025.pdf",
    },
    {
        "id": "irs_i1040gi_2025",
        "title": "IRS 2025 Instructions for Form 1040 (contains 2025 EIC Table)",
        "period": "2025",
        "kind": "pdf",
        "url": "https://www.irs.gov/pub/irs-prior/i1040gi--2025.pdf",
        "path": "irs/2025/i1040gi--2025.pdf",
    },
    {
        "id": "irs_p596_2024",
        "title": "IRS Publication 596 (2024) - Earned Income Credit (contains 2024 EIC Table)",
        "period": "2024",
        "kind": "pdf",
        "url": "https://www.irs.gov/pub/irs-prior/p596--2024.pdf",
        "path": "irs/2024/p596--2024.pdf",
    },
    {
        "id": "irs_i1040gi_2024",
        "title": "IRS 2024 Instructions for Form 1040 (contains 2024 EIC Table)",
        "period": "2024",
        "kind": "pdf",
        "url": "https://www.irs.gov/pub/irs-prior/i1040gi--2024.pdf",
        "path": "irs/2024/i1040gi--2024.pdf",
    },
    {
        "id": "irs_p596_2026",
        "title": "IRS Publication 596 (2026) - Earned Income Credit (contains 2026 EIC Table)",
        "period": "2026",
        "kind": "pdf",
        "url": "https://www.irs.gov/pub/irs-prior/p596--2026.pdf",
        "path": "irs/2026/p596--2026.pdf",
    },
    {
        "id": "26_cfr_1.152-4",
        "title": "26 CFR § 1.152-4 - Special rule for a child of divorced or separated parents or parents who live apart",
        "period": "annual_edition_2025-04-01",
        "kind": "xml",
        "url": "https://www.govinfo.gov/content/pkg/CFR-2025-title26-vol3/xml/CFR-2025-title26-vol3-sec1-152-4.xml",
        "path": "cfr/26_cfr_1.152-4.xml",
        "text_path": "cfr/26_cfr_1.152-4.txt",
    },
    {
        "id": "26_cfr_1.32-2",
        "title": "26 CFR § 1.32-2 - Earned income credit for taxable years beginning after December 31, 1978",
        "period": "annual_edition_2025-04-01",
        "kind": "xml",
        "url": "https://www.govinfo.gov/content/pkg/CFR-2025-title26-vol1/xml/CFR-2025-title26-vol1-sec1-32-2.xml",
        "path": "cfr/26_cfr_1.32-2.xml",
        "text_path": "cfr/26_cfr_1.32-2.txt",
    },
    {
        "id": "irs_rp_2023_34",
        "title": "Rev. Proc. 2023-34 - 2024 inflation-adjusted items",
        "period": "2024",
        "kind": "pdf",
        "url": "https://www.irs.gov/pub/irs-drop/rp-23-34.pdf",
        "path": "irs/2024/rp-23-34.pdf",
    },
    {
        "id": "irs_rp_2024_40",
        "title": "Rev. Proc. 2024-40 - 2025 inflation-adjusted items",
        "period": "2025",
        "kind": "pdf",
        "url": "https://www.irs.gov/pub/irs-drop/rp-24-40.pdf",
        "path": "irs/2025/rp-24-40.pdf",
    },
    {
        "id": "irs_rp_2025_32",
        "title": "Rev. Proc. 2025-32 - 2026 inflation-adjusted items",
        "period": "2026",
        "kind": "pdf",
        "url": "https://www.irs.gov/pub/irs-drop/rp-25-32.pdf",
        "path": "irs/2026/rp-25-32.pdf",
    },
    {
        "id": "hr_2347_119_enr",
        "title": "H.R. 2347 (119th Congress), enrolled bill; reported as Pub. L. 119-155",
        "period": "enacted_2026-12-03",
        "kind": "html",
        "url": "https://www.govinfo.gov/content/pkg/BILLS-119hr2347enr/html/BILLS-119hr2347enr.htm",
        "path": "public_laws/BILLS-119hr2347enr.htm",
        "text_path": "public_laws/BILLS-119hr2347enr.txt",
    },
]

SOURCES += [
    {
        "id": f"26_usc_{section}_olrc",
        "title": f"26 U.S.C. § {section} - Office of the Law Revision Counsel",
        "period": "current_as_of_download",
        "kind": "usc_html",
        "url": f"https://uscode.house.gov/us/usc/t26/s{section}/",
        "path": f"usc/26_usc_{section}.html",
        "text_path": f"usc/26_usc_{section}.txt",
    }
    for section in ("2", "32", "152", "1401", "1402", "164", "61", "62", "72", "165", "402")
]


class _TextExtractor(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "nav", "header", "footer", "svg"}
    BLOCK_TAGS = {
        "p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
        "section", "article", "blockquote", "dd", "dt",
    }

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._skip_depth = 0
        self._parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
        elif self._skip_depth == 0 and tag in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1
        elif self._skip_depth == 0 and tag in self.BLOCK_TAGS:
            self._parts.append("\n")

    def handle_data(self, data):
        if self._skip_depth == 0:
            self._parts.append(data)

    def get_text(self):
        raw = "".join(self._parts)
        lines = [" ".join(line.split()) for line in raw.splitlines()]
        cleaned = []
        blank = False
        for line in lines:
            if not line:
                if not blank:
                    cleaned.append("")
                blank = True
            else:
                cleaned.append(line)
                blank = False
        return "\n".join(cleaned).strip() + "\n"


def system_timestamp():
    full = subprocess.run(
        ["date", "+%Y-%m-%d %H:%M:%S %Z (UTC%z)"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    date_only = subprocess.run(
        ["date", "+%Y-%m-%d"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return full, date_only


def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
        content_type = resp.headers.get("Content-Type", "")
        final_url = resp.geturl()
        status = resp.status
    return data, content_type, final_url, status


def extract_usc_text(html_bytes):
    parser = _TextExtractor()
    parser.feed(html_bytes.decode("utf-8", errors="replace"))
    return parser.get_text()


def validate(source, data):
    if not data:
        raise ValueError(f"{source['id']}: downloaded 0 bytes")
    if source["kind"] == "pdf" and not data.startswith(b"%PDF-"):
        raise ValueError(f"{source['id']}: expected PDF header, got {data[:16]!r}")
    if source["kind"] in ("usc_html", "html") and b"<html" not in data[:4096].lower():
        raise ValueError(f"{source['id']}: expected HTML document")
    if source["kind"] == "xml" and not data.startswith(b"<?xml"):
        raise ValueError(f"{source['id']}: expected XML document")


def fetch_all(lawtext_dir=LAWTEXT_DIR, selected_ids=None):
    lawtext_dir.mkdir(parents=True, exist_ok=True)
    downloaded_at, download_date = system_timestamp()

    existing_entries = {}
    manifest_path = lawtext_dir / "manifest.json"
    if manifest_path.exists():
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        for entry in old.get("sources", []):
            existing_entries[entry["id"]] = entry

    for source in SOURCES:
        if selected_ids and source["id"] not in selected_ids:
            continue
        dest = lawtext_dir / source["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)

        print(f"Fetching {source['id']} from {source['url']} ...")
        data, content_type, final_url, status = download(source["url"])
        validate(source, data)

        dest.write_bytes(data)
        sha256 = hashlib.sha256(data).hexdigest()

        meta = {
            "id": source["id"],
            "title": source["title"],
            "period": source["period"],
            "url": source["url"],
            "final_url": final_url,
            "http_status": status,
            "content_type": content_type,
            "download_date": download_date,
            "downloaded_at": downloaded_at,
            "size_bytes": len(data),
            "sha256": sha256,
            "path": source["path"],
        }

        if "text_path" in source:
            text_dest = lawtext_dir / source["text_path"]
            body = extract_usc_text(data)
            header = (
                f"Source: {source['title']}\n"
                f"URL: {source['url']}\n"
                f"Final URL: {final_url}\n"
                f"Download date: {download_date}\n"
                f"Downloaded at: {downloaded_at}\n"
                f"SHA-256 (HTML): {sha256}\n"
                + ("=" * 72)
                + "\n\n"
            )
            text_dest.write_text(header + body, encoding="utf-8")
            meta["text_path"] = source["text_path"]

        meta_path = dest.with_suffix(dest.suffix + ".meta.json")
        meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        existing_entries[source["id"]] = meta
        print(f"  Saved {source['path']} ({len(data):,} bytes, sha256={sha256[:12]}...)")

    manifest = {
        "updated_at": downloaded_at,
        "sources": [existing_entries[s["id"]] for s in SOURCES if s["id"] in existing_entries],
    }
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {manifest_path}")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="+", help="Fetch only the listed source IDs")
    parser.add_argument("--out", type=Path, default=LAWTEXT_DIR, help="Output directory")
    args = parser.parse_args(argv)
    try:
        fetch_all(lawtext_dir=args.out, selected_ids=set(args.only) if args.only else None)
    except (urllib.error.URLError, ValueError) as exc:
        raise SystemExit(f"error: {exc}")


if __name__ == "__main__":
    main()
