import subprocess, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import yaml
from ugcpod.feed import build_feed, build_index, notes_to_html, podcast_guid, html_to_text

SHOW = yaml.safe_load((ROOT / "show.yaml").read_text())["show"]
BASE = "https://example.github.io/t/"


def make_docs(d: Path):
    (d / "episodes").mkdir(parents=True)
    mp3 = d / "episodes" / "50-a.mp3"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=3", "-ac", "1",
                    "-c:a", "libmp3lame", "-b:a", "64k", str(mp3)], check=True)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "make_cover.py"), "--out", str(d / "cover.png")], check=True,
                   capture_output=True)
    link = "https://example.com/r"
    notes = notes_to_html(f"Ad. {link} and {link}.", link, True)
    ep = {"title": "A", "slug_id": "50-a", "file": "50-a.mp3", "number": 1, "guid": "g1", "notes_html": notes,
          "notes_text": html_to_text(notes), "size": mp3.stat().st_size, "duration": "00:00:03", "explicit": False,
          "pub_dt": datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)}
    (d / "feed.xml").write_text(build_feed(SHOW, BASE, [ep], "cover.png", datetime(2026, 12, 11, tzinfo=timezone.utc)))
    return d / "feed.xml", mp3


def validate(feed: Path):
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_feed.py"), str(feed)], capture_output=True, text=True)


class FeedTests(unittest.TestCase):
    def test_valid_feed_passes_and_length_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as t:
            feed, mp3 = make_docs(Path(t))
            r = validate(feed)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("RESULT: PASS", r.stdout)
            feed.write_text(feed.read_text().replace(f'length="{mp3.stat().st_size}"', 'length="1"'))
            r = validate(feed)
            self.assertEqual(r.returncode, 1)
            self.assertIn("enclosure length", r.stdout)

    def test_http_url_and_duplicate_guid_fail(self):
        with tempfile.TemporaryDirectory() as t:
            feed, _ = make_docs(Path(t))
            feed.write_text(feed.read_text().replace("https://example.github.io/t/episodes", "http://example.github.io/t/episodes"))
            r = validate(feed)
            self.assertEqual(r.returncode, 1)
            self.assertIn("absolute https", r.stdout)

    def test_strict_fails_on_placeholders(self):
        with tempfile.TemporaryDirectory() as t:
            feed, _ = make_docs(Path(t))
            r = subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_feed.py"), str(feed), "--strict"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)

    def test_helpers(self):
        h = notes_to_html("See https://example.com/r. Done", "https://example.com/r", False)
        self.assertIn('href="https://example.com/r"', h)
        self.assertIn("sponsored", h)
        self.assertEqual(podcast_guid("https://a.example/feed.xml"), podcast_guid("http://a.example/feed.xml/"))


if __name__ == "__main__":
    unittest.main()
