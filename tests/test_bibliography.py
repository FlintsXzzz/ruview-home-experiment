"""Tests for scripts/bibliography.py (pure parsers and extraction)."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import bibliography as bib


ARXIV_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2301.00250v1</id>
    <published>2022-12-31T18:00:00Z</published>
    <title>DensePose From WiFi</title>
    <summary>A short summary.</summary>
    <author><name>Jiaqi Geng</name></author>
    <author><name>Dong Huang</name></author>
    <author><name>Fernando De la Torre</name></author>
  </entry>
</feed>
"""

CROSSREF = {"message": {
    "title": ["Non-Invasive Detection of Moving and Stationary Human With WiFi"],
    "author": [{"given": "Chenshu", "family": "Wu"},
               {"given": "Zheng", "family": "Yang"}],
    "issued": {"date-parts": [[2015, 5]]},
    "container-title": ["IEEE Journal on Selected Areas in Communications"],
}}


class ExtractionTests(unittest.TestCase):
    def test_canonical_refs(self):
        self.assertEqual(list(bib.canonical_refs("https://arxiv.org/abs/2301.00250")),
                         [("arxiv", "2301.00250")])
        self.assertEqual(list(bib.canonical_refs("https://arxiv.org/pdf/1907.03994")),
                         [("arxiv", "1907.03994")])
        self.assertEqual(list(bib.canonical_refs("https://doi.org/10.1109/JSAC.2015.2430294")),
                         [("doi", "10.1109/jsac.2015.2430294")])
        self.assertEqual(list(bib.canonical_refs("https://dl.acm.org/doi/10.1145/3191755")),
                         [("doi", "10.1145/3191755")])
        self.assertEqual(list(bib.canonical_refs("https://www.nature.com/articles/s41598-025-99694-2")),
                         [("doi", "10.1038/s41598-025-99694-2")])
        self.assertEqual(list(bib.canonical_refs("https://example.com/nothing")), [])

    def test_extract_refs_dedupes_and_records_locations(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "docs").mkdir()
            (root / "docs" / "a.md").write_text(
                "see https://arxiv.org/abs/2301.00250 and https://arxiv.org/pdf/2301.00250\n"
                "also https://doi.org/10.1145/3191755\n", encoding="utf-8")
            (root / "README.md").write_text(
                "again https://arxiv.org/abs/2301.00250\n", encoding="utf-8")
            refs = bib.extract_refs(root)
            self.assertEqual(len(refs), 2)
            arxiv = refs[("arxiv", "2301.00250")]
            self.assertEqual(set(arxiv["cited"]), {"README.md:1", "docs/a.md:1"})
            self.assertIn(("doi", "10.1145/3191755"), refs)


class ApiParsingTests(unittest.TestCase):
    def test_parse_arxiv_feed(self):
        meta = bib.parse_arxiv_feed(ARXIV_XML)
        self.assertIn("2301.00250", meta)
        self.assertEqual(meta["2301.00250"]["title"], "DensePose From WiFi")
        self.assertEqual(meta["2301.00250"]["authors"],
                         ["Jiaqi Geng", "Dong Huang", "Fernando De la Torre"])
        self.assertEqual(meta["2301.00250"]["published"], "2022-12-31")

    def test_parse_arxiv_feed_without_entries(self):
        self.assertEqual(bib.parse_arxiv_feed(
            '<feed xmlns="http://www.w3.org/2005/Atom"></feed>'), {})
        self.assertEqual(bib.parse_arxiv_feed("not xml"), {})

    def test_parse_crossref(self):
        meta = bib.parse_crossref(CROSSREF)
        self.assertEqual(meta["year"], 2015)
        self.assertEqual(meta["authors"], ["Chenshu Wu", "Zheng Yang"])
        self.assertEqual(meta["container"],
                         "IEEE Journal on Selected Areas in Communications")
        self.assertEqual(bib.parse_crossref({}), {"title": "", "authors": [],
                                                 "year": None, "container": ""})


class RenderingTests(unittest.TestCase):
    def test_build_and_render(self):
        refs = {("arxiv", "2301.00250"): {"cited": ["a.md:1"]},
                ("doi", "10.1145/3191755"): {"cited": ["b.md:2"]},
                ("arxiv", "9999.99999"): {"cited": ["c.md:3"]}}
        arxiv_meta = bib.parse_arxiv_feed(ARXIV_XML)
        crossref_meta = {"10.1145/3191755": bib.parse_crossref(CROSSREF)}
        entries = bib.build_entries(refs, arxiv_meta, crossref_meta)
        self.assertEqual(len(entries), 3)
        self.assertFalse(next(e for e in entries if e["id"] == "9999.99999")["resolved"])

        md = bib.render_markdown(entries, "2026-12-23")
        self.assertIn("DensePose From WiFi", md)
        self.assertIn("https://doi.org/10.1145/3191755", md)
        self.assertIn("3 references, 1 unresolved", md)
        self.assertIn("⚠", md)

    def test_pipe_characters_are_escaped(self):
        refs = {("arxiv", "2301.00250"): {"cited": ["a.md:1"]}}
        entries = bib.build_entries(
            refs, {"2301.00250": {"title": "a | b", "authors": ["x"],
                                  "published": "2022", "summary": ""}}, {})
        self.assertIn("a \\| b", bib.render_markdown(entries, "2026-12-23"))


if __name__ == "__main__":
    unittest.main()
