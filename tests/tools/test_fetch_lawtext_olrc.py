"""scripts/fetch_lawtext.py pulls statutes and regulations from official government sites only."""

import hashlib
import json
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from scripts.fetch_lawtext import SOURCES

ROOT = Path(__file__).resolve().parents[2]
SECTIONS = ("2", "32", "152", "1401", "1402", "164", "61", "62", "72", "165", "402")


class FetchLawtextOlrcTest(unittest.TestCase):
    def olrc(self, section):
        return next(s for s in SOURCES if s["url"] == f"https://uscode.house.gov/us/usc/t26/s{section}/")

    def test_every_section_has_an_olrc_source(self):
        for section in SECTIONS:
            with self.subTest(section=section):
                self.assertEqual(self.olrc(section)["path"], f"usc/26_usc_{section}.html")

    def test_every_source_is_a_government_site(self):
        for source in SOURCES:
            with self.subTest(source=source["id"]):
                self.assertTrue(urlsplit(source["url"]).hostname.endswith(".gov"), source["url"])

    def test_manifest_lists_the_stored_files(self):
        manifest = json.loads((ROOT / "lawtext" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual([e["id"] for e in manifest["sources"]], [s["id"] for s in SOURCES])
        for entry in manifest["sources"]:
            with self.subTest(source=entry["id"]):
                data = (ROOT / "lawtext" / entry["path"]).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), entry["sha256"])

    def test_embedded_statutes_come_from_the_stored_text(self):
        for section in ("2", "152"):
            with self.subTest(section=section):
                embedded = (ROOT / f"laws/federal/definitions/statute_{section}.md").read_text(encoding="utf-8")
                stored = (ROOT / f"lawtext/usc/26_usc_{section}.txt").read_text(encoding="utf-8")
                self.assertIn("uscode.house.gov", embedded)
                self.assertIn(embedded.split("```\n\n", 1)[1].strip(), stored)

    def test_stored_olrc_pages_match_meta_and_version_md(self):
        version_md = (ROOT / "lawtext" / "usc" / "VERSION.md").read_text(encoding="utf-8")
        for section in SECTIONS:
            with self.subTest(section=section):
                path = ROOT / "lawtext" / self.olrc(section)["path"]
                sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
                meta = json.loads(path.with_suffix(".html.meta.json").read_text(encoding="utf-8"))
                self.assertEqual(meta["sha256"], sha256)
                self.assertIn(f"s{section} {sha256}", version_md)


if __name__ == "__main__":
    unittest.main()
