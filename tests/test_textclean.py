import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import yaml
from ugcpod.textclean import clean_for_speech, parse_frontmatter, parse_script, slugify, brand_for_row

CFG = yaml.safe_load((Path(__file__).resolve().parent.parent / "show.yaml").read_text())
EPS = CFG["episodes"]


class Clean(unittest.TestCase):
    def test_strips_markup_and_directions(self):
        body = '# T\n\n**On screen:** card\n\n[intro music]\n\n## [0:00] Open\n"Hello **world** [pause] and _more_."\n- item one\n<!-- hidden -->\nSee [page](https://a.example/x) or https://b.example/y (Ad).\n'
        spoken, _ = clean_for_speech(body, EPS)
        self.assertNotIn("hidden", spoken)
        self.assertNotIn("intro", spoken)
        self.assertNotIn("On screen", spoken)
        self.assertNotIn("http", spoken)
        self.assertNotIn("**", spoken)
        self.assertIn("Hello world and more.", spoken)
        self.assertIn("See page or the link in the show notes.", spoken)
        self.assertIn("item one.", spoken)

    def test_show_notes_not_spoken_but_captured(self):
        body = "Spoken line here.\n\n## Show notes\nNotes text with https://x.example/r\n"
        spoken, notes = clean_for_speech(body, EPS)
        self.assertEqual(spoken, "Spoken line here.")
        self.assertIn("Notes text", notes)

    def test_spoken_markers_win(self):
        body = "Skip this.\n<!-- SPOKEN -->\nOnly this part.\n<!-- /SPOKEN -->\nSkip that."
        spoken, _ = clean_for_speech(body, EPS)
        self.assertEqual(spoken, "Only this part.")

    def test_loose_frontmatter_with_colons(self):
        meta, body = parse_frontmatter("---\ntitle: A Title\nstatus: DRAFT - not published. Prop affiliate: needs Syd\n---\nBody")
        self.assertEqual(meta["title"], "A Title")
        self.assertIn("needs Syd", meta["status"])
        self.assertEqual(body, "Body")

    def test_slug_and_row_mapping(self):
        self.assertEqual(slugify("Funded Trader Markets (FTM)!"), "funded-trader-markets-ftm")
        rows = [{"a": 1}, {"a": 2}]
        self.assertEqual(brand_for_row(rows, 51, 50), {"a": 2})
        self.assertEqual(brand_for_row(rows, 99, 50), {})

    def test_forbidden_term_blocks(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "50-x.md"
            p.write_text("# X\n\nThis mentions TradingLookup aloud and has enough words to pass the length check easily okay.\n")
            with self.assertRaises(ValueError):
                parse_script(p, CFG, [])

    def test_filename_fallbacks(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "77-some-brand.txt"
            p.write_text("word " * 30)
            s = parse_script(p, CFG, [])
            self.assertEqual((s.row, s.slug, s.meta["title"]), (77, "some-brand", "Some Brand"))


if __name__ == "__main__":
    unittest.main()
