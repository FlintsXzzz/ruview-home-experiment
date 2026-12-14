"""Tests for scripts/check_links.py."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_links as cl


class TestFindLinks(unittest.TestCase):
    def test_extracts_relative_only(self):
        md = (
            "[a](docs/x.md) [b](https://example.com) [c](#anchor) "
            "[d](PLAN.md#step-1) [e](mailto:x@y.z)"
        )
        self.assertEqual(cl.find_links(md), ["docs/x.md", "PLAN.md"])

    def test_image_links_included(self):
        self.assertEqual(
            cl.find_links('<img src="assets/a.svg"> [i](assets/a.svg)'),
            ["assets/a.svg"],
        )


class TestCheckTree(unittest.TestCase):
    def test_good_and_broken_links(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "docs").mkdir()
            (root / "docs" / "x.md").write_text("# x\n")
            (root / "README.md").write_text("[ok](docs/x.md) [bad](docs/missing.md)\n")
            broken = cl.check(root)
            self.assertEqual(len(broken), 1)
            self.assertIn("docs/missing.md", broken[0])

    def test_all_good(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "a.md").write_text("# a\n")
            (root / "README.md").write_text("[a](a.md)\n")
            self.assertEqual(cl.check(root), [])

    def test_missing_root_raises(self):
        with self.assertRaises(ValueError):
            cl.check("/nonexistent/ruview-check-root")

    def test_absolute_link_is_broken(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "README.md").write_text("[x](/etc/passwd)\n")
            broken = cl.check(root)
            self.assertEqual(len(broken), 1)

    def test_single_quoted_title_and_img(self):
        md = "[a](x.md 'title') <IMG SRC='y.png'>"
        self.assertEqual(cl.find_links(md), ["x.md", "y.png"])


if __name__ == "__main__":
    unittest.main()
