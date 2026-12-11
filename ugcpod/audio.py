"""Text to speech with edge-tts (free, no key), then normalise to a CBR mono MP3 with ffmpeg and measure it."""
from __future__ import annotations

import asyncio
import json
import random
import subprocess
from pathlib import Path

import edge_tts


class TTSError(RuntimeError):
    pass


def ffprobe(path: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True, text=True)
    if out.returncode != 0:
        raise TTSError(f"ffprobe failed on {path.name}: {out.stderr.strip()[:200]}")
    data = json.loads(out.stdout)
    streams = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
    if not streams:
        raise TTSError(f"{path.name}: no audio stream")
    s = streams[0]
    return {
        "codec": s.get("codec_name"),
        "sample_rate": int(s.get("sample_rate", 0)),
        "channels": int(s.get("channels", 0)),
        "bit_rate": int(s.get("bit_rate") or data["format"].get("bit_rate") or 0),
        "duration": float(data["format"].get("duration") or 0),
        "size": int(data["format"].get("size") or path.stat().st_size),
    }


def fmt_duration(seconds: float) -> str:
    total = int(round(seconds))
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


async def _run(cmd: list[str]) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    out, _ = await proc.communicate()
    return proc.returncode, out.decode(errors="replace")


async def synthesize(text: str, voice: str, out_path: Path, *, rate="+0%", pitch="+0Hz", volume="+0%",
                     audio: dict | None = None, tags: dict | None = None, retries: int = 5,
                     attempt_timeout: float = 420.0, log=print) -> dict:
    """Write out_path atomically. Returns ffprobe info. Retries with exponential backoff and jitter."""
    audio = audio or {}
    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw = out_path.with_suffix(".raw.tmp")
    final_tmp = out_path.with_suffix(".mp3.tmp")
    last: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, volume=volume, connect_timeout=40, receive_timeout=180)
            await asyncio.wait_for(comm.save(str(raw)), timeout=attempt_timeout)
            if not raw.exists() or raw.stat().st_size < 2000:
                raise TTSError("service returned almost no audio")
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-vn", "-ac", "1",
                   "-ar", str(audio.get("sample_rate", 44100))]
            if audio.get("loudnorm", True):
                cmd += ["-af", "loudnorm=I=-19:TP=-1.5:LRA=11"]
            cmd += ["-c:a", "libmp3lame", "-b:a", str(audio.get("bitrate", "96k")), "-id3v2_version", "3"]
            for k, v in (tags or {}).items():
                cmd += ["-metadata", f"{k}={v}"]
            cmd += ["-f", "mp3", str(final_tmp)]
            code, msg = await _run(cmd)
            if code != 0:
                raise TTSError(f"ffmpeg failed: {msg.strip()[:300]}")
            info = ffprobe(final_tmp)
            if info["codec"] != "mp3" or info["duration"] < 1.0:
                raise TTSError(f"unexpected output: {info}")
            final_tmp.replace(out_path)
            return info
        except Exception as exc:  # noqa: BLE001 - retry on any transient failure, then raise
            last = exc
            wait = min(60.0, 3.0 * 2 ** (attempt - 1)) + random.uniform(0, 2)
            log(f"    attempt {attempt}/{retries} failed for {out_path.name} ({type(exc).__name__}: {str(exc)[:120]}); "
                + (f"retrying in {wait:.0f}s" if attempt < retries else "giving up"))
            if attempt < retries:
                await asyncio.sleep(wait)
        finally:
            for p in (raw, final_tmp):
                if p.exists() and p != out_path:
                    p.unlink(missing_ok=True)
    raise TTSError(f"{out_path.name}: failed after {retries} attempts: {last}")
