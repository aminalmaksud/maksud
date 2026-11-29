"""Everything that talks to YouTube, through yt-dlp."""
import difflib
import json
import re

from yt_dlp import YoutubeDL
from yt_dlp.utils import download_range_func


def _base_opts(settings):
    opts = {"quiet": True, "no_warnings": True, "noprogress": True}
    browser = (settings.get("cookies_browser") or "").strip().lower()
    if browser and browser != "none":
        # Uses your logged-in browser session when YouTube asks
        # "Sign in to confirm you're not a bot".
        opts["cookiesfrombrowser"] = (browser,)
    return opts


def search(query, n, settings):
    """Return lightweight metadata for the top n YouTube results."""
    opts = {**_base_opts(settings), "extract_flat": "in_playlist", "skip_download": True}
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch{n}:{query}", download=False)
    out = []
    for e in (info or {}).get("entries") or []:
        if not e or not e.get("id"):
            continue
        if e.get("live_status") in ("is_live", "is_upcoming"):
            continue
        out.append({
            "id": e["id"],
            "title": e.get("title") or "",
            "channel": e.get("channel") or e.get("uploader") or "",
            "duration": e.get("duration"),
            "views": e.get("view_count"),
            "url": f"https://www.youtube.com/watch?v={e['id']}",
            "thumb": f"https://i.ytimg.com/vi/{e['id']}/mqdefault.jpg",
        })
    return out


def video_details(video_id, settings, lang="en"):
    """Full metadata + timestamped transcript (if YouTube has captions)."""
    opts = {**_base_opts(settings), "skip_download": True}
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
        transcript = []
        track = _pick_caption_track(info, lang)
        if track:
            try:
                raw = ydl.urlopen(track["url"]).read().decode("utf-8", "replace")
                transcript = parse_json3(raw)
            except Exception:
                transcript = []
    return {
        "id": video_id,
        "title": info.get("title") or "",
        "duration": info.get("duration"),
        "description": (info.get("description") or "")[:2000],
        "chapters": [
            {"start": c.get("start_time"), "title": c.get("title")}
            for c in info.get("chapters") or []
        ],
        "transcript": transcript,
    }


def _pick_caption_track(info, lang):
    for source in ("subtitles", "automatic_captions"):
        tracks = info.get(source) or {}
        keys = [k for k in tracks if k == lang] + [k for k in tracks if k.startswith(lang + "-")]
        for k in keys:
            for fmt in tracks[k]:
                if fmt.get("ext") == "json3" and fmt.get("url"):
                    return fmt
    return None


def parse_json3(raw):
    """YouTube json3 captions -> [(start_seconds, text), ...]"""
    data = json.loads(raw)
    lines = []
    for ev in data.get("events", []):
        segs = ev.get("segs")
        if not segs or "tStartMs" not in ev:
            continue
        text = "".join(s.get("utf8", "") for s in segs).replace("\n", " ").strip()
        if text:
            lines.append((ev["tStartMs"] / 1000.0, text))
    return lines


def _norm(s):
    return re.sub(r"[^\w\s]", "", s.lower()).split()


def find_quote(transcript, quote, min_ratio=0.78):
    """Fuzzy-match a spoken line against the transcript.

    Returns (start, end) seconds, or None if nothing matches well enough."""
    q = _norm(quote)
    if len(q) < 3 or not transcript:
        return None
    best = (0.0, None)
    for i in range(len(transcript)):
        for span in (1, 2, 3, 4):
            chunk = transcript[i:i + span]
            if len(chunk) < span:
                break
            words = _norm(" ".join(t for _, t in chunk))
            sm = difflib.SequenceMatcher(None, q, words, autojunk=False)
            # Share of the quote's words found in order; tiny penalty for longer spans.
            ratio = sum(b.size for b in sm.get_matching_blocks()) / len(q) - span * 0.01
            if ratio > best[0]:
                end_idx = i + span
                end = transcript[end_idx][0] if end_idx < len(transcript) else chunk[-1][0] + 4
                best = (ratio, (chunk[0][0], end))
    return best[1] if best[0] >= min_ratio else None


def transcript_text(transcript, max_chars=40000):
    out, size = [], 0
    for start, text in transcript:
        line = f"[{int(start)}s] {text}"
        size += len(line) + 1
        if size > max_chars:
            out.append("[transcript truncated]")
            break
        out.append(line)
    return "\n".join(out)


def download(video_id, out_dir, settings, start=None, end=None, on_progress=None):
    """Download a video (or just the start-end section) as mp4. Returns file path."""
    h = int(settings.get("max_height") or 1080)

    def hook(d):
        if on_progress and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if total:
                on_progress(min(99, int(d.get("downloaded_bytes", 0) * 100 / total)))

    opts = {
        **_base_opts(settings),
        "format": (
            f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/"
            f"bv*[height<={h}]+ba/b[height<={h}]/b"
        ),
        "merge_output_format": "mp4",
        "outtmpl": str(out_dir / "%(title).80B [%(id)s].%(ext)s"),
        "windowsfilenames": True,
        "progress_hooks": [hook],
        "overwrites": True,
    }
    if start is not None and end is not None:
        opts["download_ranges"] = download_range_func(None, [(float(start), float(end))])
        opts["force_keyframes_at_cuts"] = True  # frame-accurate cut points
        opts["outtmpl"] = str(
            out_dir / f"%(title).70B [%(id)s] {int(start)}s-{int(end)}s.%(ext)s"
        )
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=True)
    reqs = info.get("requested_downloads") or []
    return reqs[0].get("filepath") if reqs else None
