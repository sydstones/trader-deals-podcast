#!/usr/bin/env python3
"""One command: episode scripts -> MP3s -> docs/feed.xml + docs/index.html (GitHub Pages ready).

  .venv/bin/python build_podcast.py --base-url https://<user>.github.io/<repo>/

Nothing is published or uploaded. Output goes to --out-dir (default docs/).
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from ugcpod import __version__
from ugcpod.audio import TTSError, ffprobe, fmt_duration, synthesize
from ugcpod.feed import build_feed, build_index, html_to_text, notes_to_html
from ugcpod.textclean import Script, load_brands_csv, parse_script

REPO = Path(__file__).resolve().parent
DEFAULT_INPUT = "/workspace/system/results/ugc/content/podcast"
DEFAULT_CSV = "/workspace/system/results/ugc/brands-50-97.csv"
SCRIPT_SUFFIXES = {".md", ".markdown", ".txt", ".json"}
IGNORE_NAMES = {"readme.md", "readme.txt", "readme.markdown"}


def log(msg: str) -> None:
    print(msg, flush=True)


def find_scripts(input_dir: Path) -> list[Path]:
    files = []
    for p in sorted(input_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in SCRIPT_SUFFIXES and p.name.lower() not in IGNORE_NAMES \
                and not p.name.startswith((".", "_")):
            files.append(p)
    return files


def pick_voice(script: Script, cfg: dict, args) -> str:
    v = cfg["voices"]
    if args.voice:
        return args.voice
    if script.meta.get("voice"):
        return str(script.meta["voice"])
    pool = v.get("pool") or ["en-GB-RyanNeural"]
    if v.get("rotate", True) and not args.no_rotate and len(pool) > 1:
        idx = (script.row - int(cfg["episodes"].get("first_row", 50))) if script.row is not None else 0
        return pool[idx % len(pool)]
    return pool[0]


def content_hash(script: Script, voice: str, cfg: dict) -> str:
    v, a = cfg["voices"], cfg["audio"]
    blob = json.dumps({"text": script.spoken, "voice": voice, "rate": v.get("rate"), "pitch": v.get("pitch"),
                       "volume": v.get("volume"), "audio": a, "engine": "edge-tts", "pipeline": __version__}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def parse_dt(value) -> datetime:
    if isinstance(value, datetime):
        dt = value
    elif hasattr(value, "year"):  # date
        dt = datetime(value.year, value.month, value.day, 9, 0)
    else:
        s = str(value).strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            from email.utils import parsedate_to_datetime
            dt = parsedate_to_datetime(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def ensure_cover(out_dir: Path, input_dir: Path, force: bool) -> str:
    for cand in (input_dir, input_dir / "cover-src", input_dir / "build"):
        for name in ("cover.png", "cover.jpg", "cover.jpeg"):
            src = cand / name
            if src.exists():
                dest = out_dir / name.replace("jpeg", "jpg")
                shutil.copyfile(src, dest)
                log(f"cover: using supplied artwork {src}")
                return dest.name
    for name in ("cover.png", "cover.jpg"):
        if (out_dir / name).exists() and not force:
            return name
    import subprocess
    subprocess.run([sys.executable, str(REPO / "scripts" / "make_cover.py"), "--out", str(out_dir / "cover.png")], check=True)
    return "cover.png"


async def generate(todo: list[tuple[Script, str, str, Path]], cfg: dict, args, state: dict) -> list[str]:
    sem = asyncio.Semaphore(args.concurrency)
    failures: list[str] = []
    show, v = cfg["show"], cfg["voices"]

    async def one(i: int, script: Script, voice: str, h: str, mp3: Path):
        async with sem:
            await asyncio.sleep(args.stagger * (i % max(1, args.concurrency)))
            log(f"[{i + 1}/{len(todo)}] row {script.row} {script.slug}: {voice}, {len(script.spoken.split())} words")
            try:
                info = await synthesize(
                    script.spoken, voice, mp3, rate=v.get("rate", "+0%"), pitch=v.get("pitch", "+0Hz"),
                    volume=v.get("volume", "+0%"), audio=cfg["audio"], retries=args.retries, log=log,
                    tags={"title": script.meta["title"], "artist": show["author"], "album": show["title"],
                          "genre": "Podcast", "track": str(script.row or "")})
            except (TTSError, Exception) as exc:  # noqa: BLE001
                failures.append(f"{script.slug}: {exc}")
                log(f"    FAILED {script.slug}: {exc}")
                return
            state["episodes"][mp3.name] = {"hash": h, "voice": voice, "size": info["size"], "duration": info["duration"],
                                           "built": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            save_state(args.state_path, state)
            log(f"    ok {mp3.name}: {fmt_duration(info['duration'])}, {info['size']} bytes, {info['bit_rate'] // 1000} kbps")

    await asyncio.gather(*(one(i, *t) for i, t in enumerate(todo)))
    return failures


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
    tmp.replace(path)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input-dir", default=DEFAULT_INPUT, help="folder of episode scripts (default: %(default)s)")
    ap.add_argument("--out-dir", default=str(REPO / "docs"), help="GitHub Pages folder (default: docs/)")
    ap.add_argument("--config", default=str(REPO / "show.yaml"))
    ap.add_argument("--brands-csv", default=DEFAULT_CSV, help="brands-50-97.csv for title/link fallbacks; 'none' to skip")
    ap.add_argument("--base-url", help="public https URL of the out dir, e.g. https://<user>.github.io/<repo>/")
    ap.add_argument("--only", help="comma-separated row numbers or slugs")
    ap.add_argument("--limit", type=int, help="build at most N episodes (lowest rows first)")
    ap.add_argument("--force", action="store_true", help="regenerate audio even if unchanged")
    ap.add_argument("--voice", help="use one voice for every episode")
    ap.add_argument("--no-rotate", action="store_true", help="first pool voice for every episode")
    ap.add_argument("--concurrency", type=int, default=2, help="parallel TTS jobs (default 3)")
    ap.add_argument("--stagger", type=float, default=1.5, help="seconds between starting parallel jobs")
    ap.add_argument("--retries", type=int, default=8)
    ap.add_argument("--dry-run", action="store_true", help="parse and clean only: no audio, no files written")
    ap.add_argument("--print-text", action="store_true", help="with --dry-run: print each cleaned spoken text")
    ap.add_argument("--state", help="state file (default: state/<out-dir name>.json)")
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text())
    show, eps_cfg = cfg["show"], cfg["episodes"]
    base_url = args.base_url or show["base_url"]
    if not base_url.startswith("https://"):
        log("ERROR: --base-url must be an https:// URL (Apple Podcasts, Spotify and Amazon Music require https)")
        return 2
    input_dir, out_dir = Path(args.input_dir), Path(args.out_dir)
    if not input_dir.is_dir():
        log(f"ERROR: input dir not found: {input_dir}")
        return 2
    args.state_path = Path(args.state) if args.state else REPO / "state" / f"{out_dir.name}.json"
    brands = [] if args.brands_csv.lower() == "none" else load_brands_csv(Path(args.brands_csv))

    files = find_scripts(input_dir)
    log(f"found {len(files)} script file(s) in {input_dir}; brands csv rows: {len(brands)}")
    scripts: list[Script] = []
    errors = 0
    for f in files:
        try:
            s = parse_script(f, cfg, brands)
        except Exception as exc:  # noqa: BLE001
            log(f"ERROR parsing {f.name}: {exc}")
            errors += 1
            continue
        for w in s.warnings:
            log(f"  warn {f.name}: {w}")
        scripts.append(s)
    scripts.sort(key=lambda s: (s.row if s.row is not None else 10**6, s.slug))
    seen = {}
    for s in scripts:
        key = (s.row, s.slug)
        if key in seen:
            log(f"ERROR: duplicate episode {key}: {seen[key].name} and {s.path.name}")
            errors += 1
        seen[key] = s.path
    if args.only:
        wanted = {w.strip() for w in args.only.split(",") if w.strip()}
        scripts = [s for s in scripts if str(s.row) in wanted or s.slug in wanted]
    if args.limit:
        scripts = scripts[: args.limit]
    if errors:
        log(f"stopping: {errors} script error(s) above")
        return 1
    if not scripts:
        log("no scripts to build (Francesca's folder is empty or --only matched nothing)")
        return 0

    if args.dry_run:
        for s in scripts:
            voice = pick_voice(s, cfg, args)
            log(f"- row {s.row} {s.slug}: {s.meta['title']!r} | {voice} | {len(s.spoken.split())} words "
                f"(~{len(s.spoken.split()) / 150:.1f} min) | notes {len(s.notes_md)} chars | link {'yes' if s.meta['link'] else 'NO'}")
            if args.print_text:
                log("  ----\n" + s.spoken + "\n  ----")
        log("dry run: nothing written")
        return 0

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "episodes").mkdir(exist_ok=True)
    (out_dir / ".nojekyll").touch()
    state = json.loads(args.state_path.read_text()) if args.state_path.exists() else {"episodes": {}}
    state.setdefault("episodes", {})
    if "first_pub" not in state:
        state["first_pub"] = (datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(hours=6)).isoformat()
    first_pub = parse_dt(state["first_pub"])

    plan = []
    for s in scripts:
        voice = pick_voice(s, cfg, args)
        fname = f"{s.row}-{s.slug}.mp3" if s.row is not None else f"{s.slug}.mp3"
        mp3 = out_dir / "episodes" / fname
        h = content_hash(s, voice, cfg)
        prev = state["episodes"].get(fname)
        fresh = (not args.force) and prev and prev.get("hash") == h and mp3.exists() and mp3.stat().st_size == prev.get("size")
        plan.append((s, voice, h, mp3, bool(fresh)))
    todo = [(s, v, h, m) for s, v, h, m, fresh in plan if not fresh]
    log(f"{len(plan) - len(todo)} cached, {len(todo)} to generate (concurrency {args.concurrency})")
    failures = asyncio.run(generate(todo, cfg, args, state)) if todo else []

    cover = ensure_cover(out_dir, input_dir, False)
    now = datetime.now(timezone.utc)
    first_row = int(eps_cfg.get("first_row", 50))
    episodes = []
    for n, (s, voice, h, mp3, _fresh) in enumerate(plan, start=1):
        if mp3.name not in state["episodes"] or not mp3.exists():
            continue
        info = ffprobe(mp3)
        number = (s.row - first_row + 1) if s.row is not None and s.row >= first_row else n
        if s.meta.get("pubdate") or s.meta.get("pub_date"):
            pub = parse_dt(s.meta.get("pubdate") or s.meta.get("pub_date"))
        else:
            pub = first_pub + timedelta(minutes=int(eps_cfg.get("interval_minutes", 5)) * (number - 1))
        if pub > now:
            log(f"ERROR: row {s.row} pubDate {pub.isoformat()} is in the future; fix first_pub/interval_minutes so every episode publishes immediately")
            return 1
        notes_html = notes_to_html(s.notes_md, s.meta["link"], bool(eps_cfg.get("append_link_to_notes", True)))
        explicit = s.meta.get("explicit", eps_cfg.get("explicit", False))
        if isinstance(explicit, str):
            explicit = explicit.strip().lower() in ("true", "yes", "1")
        episodes.append({
            "title": s.meta["title"], "slug_id": mp3.stem, "file": mp3.name, "number": number, "pub_dt": pub,
            "guid": f"ugc-podcast:{mp3.stem}", "notes_html": notes_html, "notes_text": html_to_text(notes_html),
            "size": info["size"], "duration": fmt_duration(info["duration"]), "explicit": bool(explicit)})
    save_state(args.state_path, state)
    (out_dir / "feed.xml").write_text(build_feed(show, base_url, episodes, cover, now), encoding="utf-8")
    (out_dir / "index.html").write_text(build_index(show, base_url, episodes, cover), encoding="utf-8")
    log(f"wrote {out_dir / 'feed.xml'} with {len(episodes)} episode(s), {out_dir / 'index.html'}, {cover}")
    if failures:
        log(f"{len(failures)} episode(s) FAILED (feed omits them; re-run the same command to retry only those):")
        for f in failures:
            log("  - " + f)
        return 1
    log(f"validate: .venv/bin/python scripts/validate_feed.py {out_dir / 'feed.xml'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
