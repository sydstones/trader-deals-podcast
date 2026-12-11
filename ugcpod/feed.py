"""RSS 2.0 + iTunes + podcast namespace feed and a static landing page."""
from __future__ import annotations

import html as htmllib
import re
import uuid
from datetime import datetime, timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape

import markdown as mdlib

NS = {
    "itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd",
    "atom": "http://www.w3.org/2005/Atom",
    "content": "http://purl.org/rss/1.0/modules/content/",
    "podcast": "https://podcastindex.org/namespace/1.0",
}
PODCAST_GUID_NAMESPACE = uuid.UUID("ead4c236-bf58-58c6-a2c6-a6b28d128cb6")  # podcast namespace spec


def rfc2822(dt: datetime) -> str:
    return format_datetime(dt.astimezone(timezone.utc), usegmt=True)


def cdata(text: str) -> str:
    return "<![CDATA[" + text.replace("]]>", "]]]]><![CDATA[>") + "]]>"


def notes_to_html(notes_md: str, link: str, append_link: bool) -> str:
    notes_md = re.sub(r"<!--.*?-->", "", notes_md, flags=re.S).strip()
    if append_link and link and link not in notes_md:
        notes_md += f"\n\nLink: {link}"
    out = mdlib.markdown(notes_md, extensions=["sane_lists"]) if notes_md else ""
    out = re.sub(r"<script.*?<\/script>", "", out, flags=re.S | re.I)
    # affiliate and outbound links in show notes are marked up as such
    out = re.sub(r"<a href=", '<a rel="sponsored nofollow noopener" href=', out)
    # bare URLs become links
    def linkify(m):
        return f'<a rel="sponsored nofollow noopener" href="{m.group(1)}">{m.group(1)}</a>'
    parts = re.split(r"(<a .*?</a>|<[^>]+>)", out, flags=re.S)
    for i, part in enumerate(parts):
        if i % 2 == 0:
            parts[i] = re.sub(r"(https?://[^\s<)]+?)(?=[.,;:!?]*(?:\s|<|\)|$))", linkify, part)
    return "".join(parts)


def html_to_text(h: str) -> str:
    t = re.sub(r"<br\s*/?>|</p>|</li>", "\n", h)
    t = re.sub(r"<[^>]+>", "", t)
    t = htmllib.unescape(t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def podcast_guid(feed_url: str) -> str:
    key = re.sub(r"^https?://", "", feed_url).rstrip("/")
    return str(uuid.uuid5(PODCAST_GUID_NAMESPACE, key))


def build_feed(show: dict, base_url: str, episodes: list[dict], cover_name: str, now: datetime) -> str:
    base = base_url.rstrip("/") + "/"
    feed_url = base + "feed.xml"
    desc = " ".join(str(show["description"]).split())
    if show.get("disclose_synthetic_voice"):
        desc += " Episodes are narrated with a synthetic voice."
    lang = show.get("language", "en")
    expl = "true" if show.get("explicit") else "false"
    ns = " ".join(f'xmlns:{k}="{v}"' for k, v in NS.items())
    L = [f'<?xml version="1.0" encoding="UTF-8"?>', f'<rss version="2.0" {ns}>', "<channel>"]
    add = L.append
    add(f"<title>{escape(show['title'])}</title>")
    add(f"<link>{escape(base)}</link>")
    add(f"<description>{escape(desc)}</description>")
    add(f"<language>{escape(lang)}</language>")
    add(f"<copyright>{escape(show['copyright'])}</copyright>")
    add(f"<lastBuildDate>{rfc2822(now)}</lastBuildDate>")
    add("<generator>ugc-podcast build_podcast.py</generator>")
    add(f'<atom:link href="{escape(feed_url)}" rel="self" type="application/rss+xml"/>')
    add(f"<itunes:author>{escape(show['author'])}</itunes:author>")
    add(f"<itunes:summary>{escape(desc)}</itunes:summary>")
    add(f"<itunes:type>{escape(show.get('type', 'episodic'))}</itunes:type>")
    add(f"<itunes:explicit>{expl}</itunes:explicit>")
    add("<itunes:owner>")
    add(f"<itunes:name>{escape(show['owner_name'])}</itunes:name>")
    add(f"<itunes:email>{escape(show['owner_email'])}</itunes:email>")
    add("</itunes:owner>")
    add(f'<itunes:image href="{escape(base + cover_name)}"/>')
    add("<image>")
    add(f"<url>{escape(base + cover_name)}</url><title>{escape(show['title'])}</title><link>{escape(base)}</link>")
    add("</image>")
    if show.get("subcategory"):
        add(f'<itunes:category text="{escape(show["category"])}"><itunes:category text="{escape(show["subcategory"])}"/></itunes:category>')
    else:
        add(f'<itunes:category text="{escape(show["category"])}"/>')
    add(f"<podcast:guid>{podcast_guid(feed_url)}</podcast:guid>")
    add("<podcast:medium>podcast</podcast:medium>")
    for ep in sorted(episodes, key=lambda e: (e["pub_dt"], e["number"]), reverse=True):
        add("<item>")
        add(f"<title>{escape(ep['title'])}</title>")
        add(f"<link>{escape(base + 'index.html#' + ep['slug_id'])}</link>")
        add(f'<guid isPermaLink="false">{escape(ep["guid"])}</guid>')
        add(f"<pubDate>{rfc2822(ep['pub_dt'])}</pubDate>")
        add(f"<description>{cdata(ep['notes_html'])}</description>")
        add(f"<content:encoded>{cdata(ep['notes_html'])}</content:encoded>")
        add(f'<enclosure url="{escape(base + "episodes/" + ep["file"])}" length="{ep["size"]}" type="audio/mpeg"/>')
        add(f"<itunes:title>{escape(ep['title'])}</itunes:title>")
        add(f"<itunes:summary>{escape(ep['notes_text'][:4000])}</itunes:summary>")
        add(f"<itunes:duration>{ep['duration']}</itunes:duration>")
        add(f"<itunes:explicit>{'true' if ep['explicit'] else 'false'}</itunes:explicit>")
        add("<itunes:episodeType>full</itunes:episodeType>")
        add(f"<itunes:episode>{ep['number']}</itunes:episode>")
        add("</item>")
    add("</channel>")
    add("</rss>")
    return "\n".join(L) + "\n"


def build_index(show: dict, base_url: str, episodes: list[dict], cover_name: str) -> str:
    base = base_url.rstrip("/") + "/"
    e = lambda s: htmllib.escape(str(s), quote=True)
    items = []
    for ep in sorted(episodes, key=lambda x: x["number"]):
        items.append(
            f'<article id="{e(ep["slug_id"])}"><h2>{e(ep["title"])}</h2>'
            f'<p class="meta">{e(ep["duration"])}</p>'
            f'<audio controls preload="none" src="episodes/{e(ep["file"])}"></audio>'
            f'<div class="notes">{ep["notes_html"]}</div></article>')
    desc = " ".join(str(show["description"]).split())
    return f"""<!doctype html>
<html lang="{e(show.get('language', 'en'))}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(show['title'])}</title>
<meta name="description" content="{e(desc[:300])}">
<link rel="alternate" type="application/rss+xml" title="{e(show['title'])}" href="feed.xml">
<style>body{{font:16px/1.5 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#14181f}}
img{{width:12rem;height:12rem;border-radius:.5rem}}article{{border-top:1px solid #ddd;padding-top:1rem;margin-top:1.5rem}}
.meta{{color:#666;margin:.2rem 0}}audio{{width:100%}}a{{color:#b8420f}}</style></head>
<body><header><img src="{e(cover_name)}" alt="{e(show['title'])} cover art" width="192" height="192">
<h1>{e(show['title'])}</h1><p>{e(desc)}</p>
<p><a href="feed.xml">RSS feed</a> &middot; {len(episodes)} episodes</p></header>
<main>
{chr(10).join(items)}
</main></body></html>
"""
