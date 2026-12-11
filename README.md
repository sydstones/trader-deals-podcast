# ugc-podcast: scripts to MP3s to a podcast RSS feed

Local pipeline. It turns episode scripts into MP3s (free `edge-tts` voices, no key, no spend) and writes a
GitHub Pages ready `docs/` folder with `feed.xml` (RSS 2.0 + iTunes + podcast namespace), `index.html`,
`.nojekyll` and the cover. **It publishes nothing.** Pushing `docs/` to GitHub Pages and submitting the feed to
Apple Podcasts, Spotify for Creators or Amazon Music are separate steps that need Syd's yes and his accounts.

## One-time setup (done on this box)

```bash
cd /workspace/repos/ugc-podcast
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```
Needs `ffmpeg` and `ffprobe` on the PATH.

## Build and validate

```bash
.venv/bin/python build_podcast.py --dry-run                      # parse and clean only, no audio
.venv/bin/python build_podcast.py --only 50 --base-url https://<user>.github.io/<repo>/    # pilot one
.venv/bin/python build_podcast.py --base-url https://<user>.github.io/<repo>/               # all episodes (cached ones skipped; re-run to retry failures)
.venv/bin/python scripts/validate_feed.py docs/feed.xml --expect-episodes 44 [--strict]     # --strict before the real publish
```
Changing only `--base-url` (or show notes) later is cheap: audio is cached by a hash of text, voice and audio settings, so only the feed is rewritten.
Default input: `/workspace/system/results/ugc/content/podcast/` (top level only). Output: `docs/`. If `cover.png|jpg` sits in the input folder
(or its `cover-src/`), it is copied to `docs/`; otherwise a 3000x3000 placeholder is generated (and the validator warns).

## Script format (Francesca's)

`<row>-<slug>.md` with front matter `row, slug, title, summary, referral_url`, then `# Title`, `## Show Notes`, `## Spoken Script`.
* **Only `## Spoken Script` is read aloud** (when that heading exists). URLs, markdown, `[stage directions]`, timestamps and HTML comments are removed or flattened;
  any URL that is left is spoken as "the link in the show notes".
* `## Show Notes` becomes the item `description` and `content:encoded` (markdown to HTML, links marked `rel="sponsored nofollow noopener"`).
  `referral_url` is the link (appended once to the notes if missing); front matter `title` is the episode title, `summary` the fallback description.
* Other supported formats: plain markdown (`# Title` + body), `.txt` (short first line = title), `.json` (`title, description, link, voice, script`).
  Optional keys: `pubDate, voice, explicit, slug, row`. `brands-50-97.csv` fills a missing title or link (sheet row N = CSV data row N-50).
* Exact control for other layouts: wrap the spoken part in `<!-- SPOKEN -->` ... `<!-- /SPOKEN -->`.
  Preview with `--dry-run --print-text --only <row>`.
* The build stops if spoken text contains a forbidden term (`tradinglookup`, see `show.yaml`) and warns if it contains the row's promo code (never printed).

## Options

`--input-dir --out-dir --base-url --only 50,52 --limit N --force --voice X --no-rotate --concurrency 2 --stagger 1.5 --retries 8 --dry-run --print-text --state`.
Voices rotate from the pool in `show.yaml` by row (stable); a script's own `voice` wins. Audio: ffmpeg to CBR mono 44.1 kHz 96 kbps MP3, loudness levelled (about -19 LUFS), ID3 tags.
`enclosure length` is the exact byte size and `itunes:duration` comes from ffprobe. State is in `state/docs.json`; default pubDates are fixed at first build (5 minutes apart per row).

## Before anyone publishes

1. `show.yaml` placeholders: show title, description, author, owner name, **owner email** (Apple and Spotify send a verification code there), copyright, `base_url`.
2. `docs/cover.png` is Jane's artwork (3000x3000).
3. `validate_feed.py --strict` must say `RESULT: PASS` with no warnings.
4. Check each platform's current rules for synthetic voices and affiliate content (not verified here). `disclose_synthetic_voice` adds a sentence to the show description.

## Tests

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python build_podcast.py --input-dir samples --out-dir sample-out --base-url https://example.github.io/sample/
```
`samples/` holds three SAMPLE scripts (rows 901-903); `sample-out/` is git-ignored.

## Caveat

`edge-tts` uses Microsoft's free Edge read-aloud service through an unofficial client: no key or account, but no SLA; a voice can fail
transiently (retries handle it), and it could be rate-limited or withdrawn. Terms of use for a public podcast have not been reviewed.
