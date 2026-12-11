#!/usr/bin/env python3
"""Validate docs/feed.xml for Apple Podcasts, Spotify and Amazon Music (RSS 2.0 + iTunes tags).

  .venv/bin/python scripts/validate_feed.py docs/feed.xml [--strict]

Exit 0 when there are no FAIL lines. WARN lines are placeholders or soft recommendations;
with --strict they fail too (use --strict before the real publish).
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image

NS = {"itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd", "atom": "http://www.w3.org/2005/Atom",
      "content": "http://purl.org/rss/1.0/modules/content/", "podcast": "https://podcastindex.org/namespace/1.0"}
APPLE_CATEGORIES = {"Business": {"Investing", "Careers", "Entrepreneurship", "Management", "Marketing", "Non-Profit"}}
RFC2822_RE = re.compile(r"^(Mon|Tue|Wed|Thu|Fri|Sat|Sun), \d{1,2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) \d{4} \d{2}:\d{2}:\d{2} (GMT|UTC|[+-]\d{4})$")
DURATION_RE = re.compile(r"^(\d{1,2}:)?\d{1,2}:\d{2}$|^\d+$")
PLACEHOLDER_RE = re.compile(r"YOUR-|REPLACE|example\.(com|org|net)|\.invalid", re.I)

fails: list[str] = []
warns: list[str] = []
passes = 0


def ok(cond: bool, msg: str, warn_only: bool = False) -> bool:
    global passes
    if cond:
        passes += 1
    elif warn_only:
        warns.append(msg)
    else:
        fails.append(msg)
    return cond


def q(el, path):
    return el.find(path, NS)


def text(el, path):
    t = q(el, path)
    return (t.text or "").strip() if t is not None else ""


def https_abs(url: str) -> bool:
    u = urlparse(url)
    return u.scheme == "https" and bool(u.netloc) and " " not in url


def probe_duration(path: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def probe_codec(path: Path) -> str:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return r.stdout.strip()


def hms_to_seconds(s: str) -> int:
    parts = [int(p) for p in s.split(":")]
    return sum(p * 60 ** i for i, p in enumerate(reversed(parts)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("feed", nargs="?", default="docs/feed.xml")
    ap.add_argument("--docs-dir", help="folder served at the feed's base URL (default: the feed's folder)")
    ap.add_argument("--strict", action="store_true", help="treat WARN as FAIL (before the real publish)")
    ap.add_argument("--expect-episodes", type=int, help="fail unless the feed has exactly this many items")
    args = ap.parse_args()
    feed = Path(args.feed)
    docs = Path(args.docs_dir) if args.docs_dir else feed.parent

    try:
        tree = ET.parse(feed)
    except (ET.ParseError, OSError) as exc:
        print(f"FAIL xml well-formed: {exc}")
        return 1
    ok(True, "")
    root = tree.getroot()
    ok(root.tag == "rss" and root.get("version") == "2.0", "root is not <rss version=\"2.0\">")
    raw = feed.read_text(encoding="utf-8")
    for prefix, uri in NS.items():
        ok(f'xmlns:{prefix}="{uri}"' in raw, f"namespace xmlns:{prefix}=\"{uri}\" not declared on <rss>")
    ch = root.find("channel")
    if ch is None:
        print("FAIL no <channel>")
        return 1

    for tag in ("title", "link", "description", "language", "copyright", "lastBuildDate"):
        ok(bool(text(ch, tag)), f"channel <{tag}> missing or empty")
    ok(bool(RFC2822_RE.match(text(ch, "lastBuildDate"))), "channel lastBuildDate is not RFC 2822")
    for tag in ("itunes:author", "itunes:summary", "itunes:type"):
        ok(bool(text(ch, tag)), f"channel <{tag}> missing or empty")
    ok(text(ch, "itunes:type") in ("episodic", "serial"), "itunes:type must be episodic or serial")
    ok(text(ch, "itunes:explicit") in ("true", "false", "yes", "no"), "channel itunes:explicit must be true/false")
    ok(len(text(ch, "description")) <= 4000, "channel description over 4000 characters")
    owner = q(ch, "itunes:owner")
    ok(owner is not None and text(owner, "itunes:name") != "" and "@" in text(owner, "itunes:email"),
       "itunes:owner needs itunes:name and a valid itunes:email")
    ok(not PLACEHOLDER_RE.search(text(owner, "itunes:email") if owner is not None else ""),
       "owner email is a placeholder (show.yaml owner_email)", warn_only=True)
    self_link = next((a for a in ch.findall("atom:link", NS) if a.get("rel") == "self"), None)
    ok(self_link is not None and self_link.get("type") == "application/rss+xml", "atom:link rel=self type=application/rss+xml missing")
    self_url = self_link.get("href", "") if self_link is not None else ""
    ok(https_abs(self_url) and self_url.endswith("feed.xml"), f"atom:link self must be an absolute https URL ending feed.xml (got {self_url!r})")
    ok(https_abs(text(ch, "link")), "channel <link> must be an absolute https URL")
    ok(not PLACEHOLDER_RE.search(self_url), "feed base URL is a placeholder (use --base-url / show.yaml base_url)", warn_only=True)

    cat = q(ch, "itunes:category")
    cat_name = cat.get("text") if cat is not None else None
    sub = cat.find("itunes:category", NS) if cat is not None else None
    ok(cat_name in APPLE_CATEGORIES and (sub is None or sub.get("text") in APPLE_CATEGORIES.get(cat_name, set())),
       f"itunes:category {cat_name!r}/{sub.get('text') if sub is not None else None!r} is not an Apple Podcasts category")
    ok(q(ch, "podcast:guid") is not None, "podcast:guid missing", warn_only=True)

    base = self_url[: -len("feed.xml")] if self_url.endswith("feed.xml") else ""
    img = q(ch, "itunes:image")
    img_href = img.get("href", "") if img is not None else ""
    ok(https_abs(img_href), "itunes:image href must be an absolute https URL")
    cover_path = docs / urlparse(img_href).path.rsplit("/", 1)[-1] if img_href else None
    if cover_path and ok(cover_path.exists(), f"cover file {cover_path} not found on disk"):
        with Image.open(cover_path) as im:
            w, h = im.size
            fmt = im.format
            placeholder = im.info.get("ugc-podcast-placeholder") == "1"
        ok(fmt in ("PNG", "JPEG"), f"cover must be PNG or JPEG (is {fmt})")
        ok(w == h and 1400 <= w <= 3000, f"cover must be square, 1400-3000 px (is {w}x{h})")
        ok(cover_path.stat().st_size <= 512 * 1024 * 8, "cover over 4 MB")
        ok(not placeholder, "cover is the generated PLACEHOLDER: replace docs/cover.png with real artwork", warn_only=True)
        print(f"info cover {cover_path.name}: {fmt} {w}x{h} {cover_path.stat().st_size} bytes{' (placeholder)' if placeholder else ''}")

    items = ch.findall("item")
    ok(len(items) > 0, "feed has no <item> episodes")
    if args.expect_episodes is not None:
        ok(len(items) == args.expect_episodes, f"expected {args.expect_episodes} episodes, found {len(items)}")
    guids, urls = set(), set()
    for it in items:
        t = text(it, "title") or "(untitled)"
        tag = f"[{t[:40]}]"
        for name in ("title", "link", "pubDate", "description", "itunes:title", "itunes:summary", "itunes:duration", "itunes:explicit"):
            ok(bool(text(it, name)), f"{tag} <{name}> missing or empty")
        ok(q(it, "content:encoded") is not None and bool((q(it, "content:encoded").text or "").strip()), f"{tag} content:encoded missing")
        g = q(it, "guid")
        gv = (g.text or "").strip() if g is not None else ""
        ok(bool(gv) and g.get("isPermaLink") == "false", f"{tag} guid missing or isPermaLink is not false")
        ok(gv not in guids, f"{tag} duplicate guid {gv!r}")
        guids.add(gv)
        pd = text(it, "pubDate")
        good = bool(RFC2822_RE.match(pd))
        if good:
            try:
                parsedate_to_datetime(pd)
            except (TypeError, ValueError):
                good = False
        ok(good, f"{tag} pubDate {pd!r} is not RFC 2822")
        ok(https_abs(text(it, "link")), f"{tag} <link> must be an absolute https URL")
        ok(text(it, "itunes:explicit") in ("true", "false", "yes", "no"), f"{tag} itunes:explicit must be true/false")
        ok(text(it, "itunes:episodeType") in ("full", "trailer", "bonus"), f"{tag} itunes:episodeType must be full/trailer/bonus")
        dur = text(it, "itunes:duration")
        ok(bool(DURATION_RE.match(dur)), f"{tag} itunes:duration {dur!r} is not HH:MM:SS")
        enc = q(it, "enclosure")
        if not ok(enc is not None, f"{tag} enclosure missing"):
            continue
        url = enc.get("url", "")
        ok(https_abs(url), f"{tag} enclosure url must be absolute https")
        ok(enc.get("type") == "audio/mpeg", f"{tag} enclosure type must be audio/mpeg")
        ok(url not in urls, f"{tag} duplicate enclosure url")
        urls.add(url)
        ok(base != "" and url.startswith(base), f"{tag} enclosure url is not under the feed's base URL")
        local = docs / url[len(base):] if url.startswith(base) else None
        if local is not None and ok(local.exists(), f"{tag} MP3 {local} not on disk"):
            size = local.stat().st_size
            ok(str(size) == enc.get("length"), f"{tag} enclosure length {enc.get('length')} != file size {size}")
            ok(probe_codec(local) == "mp3", f"{tag} {local.name} is not an MP3 stream")
            real = probe_duration(local)
            if DURATION_RE.match(dur):
                ok(abs(hms_to_seconds(dur) - real) <= 1.5, f"{tag} itunes:duration {dur} differs from audio {real:.1f}s")
        links = (q(it, "content:encoded").text or "") if q(it, "content:encoded") is not None else ""
        hrefs = re.findall(r'href="(https?://[^"]+)"', links)
        if hrefs:
            top = max(set(hrefs), key=hrefs.count)
            ok(hrefs.count(top) >= 3, f"{tag} show notes carry the main link {hrefs.count(top)}x (plan says 3x)", warn_only=True)
        ok("tradinglookup" not in re.sub(r"https?://\S+", "", links + t).lower(),
           f"{tag} brand name appears outside a link in the notes or title")

    for m in fails:
        print("FAIL", m)
    for m in warns:
        print("WARN", m)
    total_fail = len(fails) + (len(warns) if args.strict else 0)
    print(f"{len(items)} episode(s): {passes} checks passed, {len(fails)} failed, {len(warns)} warnings"
          + (" (strict: warnings count as failures)" if args.strict else ""))
    print("RESULT:", "PASS" if total_fail == 0 else "FAIL")
    return 0 if total_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
