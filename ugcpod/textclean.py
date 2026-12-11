"""Parse episode scripts (markdown, text, JSON) and turn them into clean spoken text plus metadata."""
from __future__ import annotations

import csv
import html
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

FM_RE = re.compile(r"\A\ufeff?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)
COMMENT_RE = re.compile(r"<!--(.*?)-->", re.S)
SPOKEN_RE = re.compile(r"<!--\s*SPOKEN\s*-->(.*?)<!--\s*/\s*SPOKEN\s*-->", re.S | re.I)
FENCE_RE = re.compile(r"^\s*(\`\`\`|~~~)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
URL_RE = re.compile(r"https?://[^\s)>\]]+|www\.[^\s)>\]]+", re.I)
MDLINK_RE = re.compile(r"\[([^\]]*)\]\(([^)]*)\)")
TIMESTAMP_RE = re.compile(r"\[\s*\d{1,2}:\d{2}(?::\d{2})?\s*(?:-\s*\d{1,2}:\d{2}(?::\d{2})?)?\s*\]\s*")
BRACKET_RE = re.compile(r"\[[^\]\n]*\]")
LABEL_RES = [
    re.compile(r"^\s*(?:\*\*|__)[^\n*_]{1,80}?:\s*(?:\*\*|__)"),      # **Label:** text
    re.compile(r"^\s*(?:\*\*|__)[^\n*_]{1,80}?(?:\*\*|__)\s*:"),      # **Label**: text
    re.compile(r"^\s*(?:on[- ]screen|visual|b-roll|music|sfx|note|director|camera|cta)\s*:", re.I),
]
EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")
EMPTY_VALUES = (None, "", [], {})


@dataclass
class Script:
    path: Path
    fmt: str
    meta: dict
    body: str
    spoken: str = ""
    notes_md: str = ""
    row: int | None = None
    slug: str = ""
    warnings: list = field(default_factory=list)


def slugify(text: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return text[:80].strip("-") or "episode"


def _loose_frontmatter(block: str) -> dict:
    """Fallback for front matter that is not strict YAML (for example unquoted colons in values)."""
    meta: dict = {}
    for line in block.splitlines():
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if m:
            val = m.group(2).strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            meta[m.group(1).lower()] = val
    return meta


def parse_frontmatter(raw: str) -> tuple[dict, str]:
    m = FM_RE.match(raw)
    if not m:
        return {}, raw
    block = m.group(1)
    try:
        data = yaml.safe_load(block)
        if not isinstance(data, dict):
            raise ValueError("front matter is not a mapping")
    except Exception:
        data = _loose_frontmatter(block)
    meta = {str(k).lower(): v for k, v in data.items()}
    return meta, raw[m.end():]


def load_brands_csv(path: Path | None) -> list[dict]:
    if not path or not Path(path).exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def brand_for_row(rows: list[dict], row: int | None, first_row: int) -> dict:
    """brands-50-97.csv has no numeric row column: sheet row N is CSV data row N - first_row."""
    if row is None or not rows:
        return {}
    idx = row - first_row
    if 0 <= idx < len(rows):
        return rows[idx]
    return {}


def _strip_fences(lines: list[str]) -> list[str]:
    out, in_fence = [], False
    for ln in lines:
        if FENCE_RE.match(ln):
            in_fence = not in_fence
            continue
        if not in_fence:
            out.append(ln)
    return out


def split_sections(body: str) -> list[tuple[str | None, int, list[str]]]:
    """Return [(heading_text, level, lines)]; the first item has heading None (text before any heading)."""
    sections: list[tuple[str | None, int, list[str]]] = [(None, 0, [])]
    for ln in _strip_fences(body.splitlines()):
        m = HEADING_RE.match(ln)
        if m:
            sections.append((m.group(2).strip(), len(m.group(1)), []))
        else:
            sections[-1][2].append(ln)
    return sections


def _heading_key(h: str) -> str:
    h = TIMESTAMP_RE.sub("", h)
    h = re.sub(r"[*_\x60]", "", h).strip().lower()
    return re.sub(r"\s*\(.*?\)\s*$", "", h).strip(" :-")


def _is_non_spoken(heading: str | None, patterns: list[str]) -> bool:
    if heading is None:
        return False
    key = _heading_key(heading)
    return any(key == p or key.startswith(p + " ") or key.startswith(p + ":") for p in patterns)


def clean_line(line: str, url_spoken: str) -> str:
    if any(r.match(line) for r in LABEL_RES):
        return ""
    s = line.strip()
    if not s or re.fullmatch(r"[-*_=\s]{3,}", s) or s.startswith("|"):
        return ""
    s = re.sub(r"^\s{0,3}>\s?", "", s)                       # blockquote
    s = re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", s)            # list marker
    s = TIMESTAMP_RE.sub("", s)
    s = MDLINK_RE.sub(lambda m: m.group(1) if m.group(1) and not URL_RE.fullmatch(m.group(1).strip()) else url_spoken, s)
    s = URL_RE.sub(url_spoken, s)
    s = BRACKET_RE.sub("", s)                                   # [pause], [intro music] and similar stage directions
    s = re.sub(r"<[^>]+>", "", s)                               # stray html tags
    s = html.unescape(s)
    s = re.sub(r"(\*\*|__|\*|_|\x60)", "", s)                   # emphasis and inline code markers
    s = re.sub(r"\(\s*ad\s*\)", "", s, flags=re.I)              # "(Ad)" tag after links
    s = EMOJI_RE.sub("", s)
    s = s.replace("&", " and ").replace("\u2014", ", ").replace("\u2013", ", ").replace(" -- ", ", ")
    s = re.sub(r"\s+([,.;:!?])", r"\1", s)
    s = s.strip().strip("\"\u201c\u201d").strip()               # whole-line spoken quotes
    s = re.sub(r"\s{2,}", " ", s)
    s = re.sub(r"(?:" + re.escape(url_spoken) + r")(?:[ ,;]+" + re.escape(url_spoken) + r")+", url_spoken, s)
    if not re.search(r"\w", s):
        return ""
    return s


def clean_for_speech(body: str, cfg_eps: dict) -> tuple[str, str]:
    """Return (spoken_text, notes_markdown). SPOKEN markers, when present, define the spoken text exactly."""
    url_spoken = cfg_eps.get("url_spoken", "the link in the show notes")
    patterns = [p.lower() for p in cfg_eps.get("non_spoken_headings", [])]
    notes_patterns = ["show notes", "description"]
    notes: list[str] = []
    for heading, _lvl, lines in split_sections(COMMENT_RE.sub(lambda m: m.group(0) if SPOKEN_RE.search(m.group(0)) else "", body)):
        if heading and _heading_key(heading) in notes_patterns:
            notes.append("\n".join(lines).strip())
    explicit = SPOKEN_RE.findall(body)
    no_comments = COMMENT_RE.sub("", body)
    if explicit:
        source_blocks = [("\n".join(_strip_fences(b.splitlines())))
                         for b in explicit]
        paragraphs = []
        for blk in source_blocks:
            paragraphs.extend(_paras(blk.splitlines(), url_spoken))
        return "\n\n".join(paragraphs), "\n\n".join(n for n in notes if n)
    paragraphs: list[str] = []
    sections = split_sections(no_comments)
    only = [h.lower() for h in cfg_eps.get("spoken_headings", ["spoken script"])]
    if any(h is not None and _heading_key(h) in only for h, _l, _x in sections):
        # a dedicated spoken section exists: read nothing else
        sections = [x for x in sections if x[0] is not None and _heading_key(x[0]) in only]
    for heading, _lvl, lines in sections:
        if _is_non_spoken(heading, patterns) and _heading_key(heading) not in only:
            continue
        paragraphs.extend(_paras(lines, url_spoken))
    return "\n\n".join(paragraphs), "\n\n".join(n for n in notes if n)


def _paras(lines: list[str], url_spoken: str) -> list[str]:
    out = []
    for ln in lines:
        c = clean_line(ln, url_spoken)
        if c:
            if not re.search(r"[.!?:;]$", c):
                c += "."
            out.append(c)
    return out


def parse_script(path: Path, cfg: dict, brands: list[dict]) -> Script:
    eps = cfg.get("episodes", {})
    first_row = int(eps.get("first_row", 50))
    raw = Path(path).read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    warnings: list[str] = []
    if suffix == ".json":
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError(f"{path.name}: JSON script must be an object")
        meta = {str(k).lower(): v for k, v in data.items()}
        body = ""
        for key in ("script", "body", "text", "content"):
            if meta.get(key):
                body = str(meta.pop(key))
                break
        fmt = "json"
    else:
        meta, body = parse_frontmatter(raw)
        fmt = "markdown" if suffix in (".md", ".markdown") else "text"

    fm = re.match(r"^(\d+)[-_ ](.+)$", path.stem)
    row = None
    if meta.get("row") not in EMPTY_VALUES:
        try:
            row = int(str(meta["row"]).strip())
        except ValueError:
            warnings.append(f"row {meta['row']!r} is not a number; using filename")
    if row is None and fm:
        row = int(fm.group(1))
    brand = brand_for_row(brands, row, first_row)

    if fmt == "text" and "title" not in meta:
        # plain text: a short first line followed by a blank line, with no sentence punctuation, is the title
        m0 = re.match(r"\s*([^\n]{3,90})\r?\n\s*\r?\n", body)
        if m0 and not re.search(r"[.!?:;,]$", m0.group(1).strip()):
            meta["title"] = m0.group(1).strip()
            body = body[m0.end():]

    h1 = None
    m = re.search(r"^#\s+(.+?)\s*#*\s*$", COMMENT_RE.sub("", body), re.M)
    if m:
        h1 = re.sub(r"[*_\x60]", "", m.group(1)).strip()

    title = next((str(v).strip() for v in (meta.get("title"), brand.get("Title to use (copy exactly)"), h1) if v not in EMPTY_VALUES), None)
    if not title:
        title = re.sub(r"[-_]+", " ", fm.group(2) if fm else path.stem).strip().title()
        warnings.append("no title in front matter, CSV or H1; derived from filename")
    link = next((str(v).strip() for v in (meta.get("link"), meta.get("referral_url"), meta.get("referral_link"), brand.get("Referral link")) if v not in EMPTY_VALUES), "")

    spoken, notes_md = clean_for_speech(body, eps)
    if fmt == "json" and not body:
        warnings.append("JSON script has no script/body/text/content field")
    slug = slugify(str(meta["slug"])) if meta.get("slug") not in EMPTY_VALUES else slugify(fm.group(2) if fm else path.stem)
    meta["title"], meta["link"] = title, link

    if not notes_md:
        for key in ("show_notes", "description", "summary", "video_description"):
            if meta.get(key) not in EMPTY_VALUES:
                notes_md = str(meta[key]).strip()
                break
    if not notes_md and spoken:
        first = spoken.split("\n\n")[0]
        notes_md = first[:400]
        warnings.append("no show notes or description; used the first spoken paragraph")

    for term in eps.get("forbidden_in_speech", []):
        if term and term.lower() in spoken.lower():
            raise ValueError(f"{path.name}: forbidden term {term!r} appears in the spoken text")
    code = (brand.get("Code to use in posts (blank = link only)") or "").strip()
    if code and re.search(r"(?<!\w)" + re.escape(code) + r"(?!\w)", spoken, re.I):
        warnings.append("the spoken text contains the row's promo code; remove it (code value not printed)")
    if not spoken or len(spoken.split()) < 20:
        warnings.append(f"spoken text is very short ({len(spoken.split())} words)")

    return Script(path=Path(path), fmt=fmt, meta=meta, body=body, spoken=spoken, notes_md=notes_md,
                  row=row, slug=slug, warnings=warnings)
