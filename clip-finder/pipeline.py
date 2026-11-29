"""Script -> scenes -> YouTube candidates -> best picks -> trimmed downloads."""
import csv
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import youtube
from llm import chat_json

# ------------------------------------------------------------------ schemas
PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "source": {"type": "string"},
                    "quote": {"type": "string"},
                    "search_queries": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["title", "description", "source", "quote", "search_queries"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["scenes"],
    "additionalProperties": False,
}

RANK_SCHEMA = {
    "type": "object",
    "properties": {
        "picks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "score": {"type": "integer"},
                    "reason": {"type": "string"},
                },
                "required": ["id", "score", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["picks"],
    "additionalProperties": False,
}

LOCATE_SCHEMA = {
    "type": "object",
    "properties": {
        "found": {"type": "boolean"},
        "start": {"type": "number"},
        "end": {"type": "number"},
        "note": {"type": "string"},
    },
    "required": ["found", "start", "end", "note"],
    "additionalProperties": False,
}

# ------------------------------------------------------------------ prompts
PLAN_SYSTEM = """You help a YouTube creator who makes videos about movies, TV series, books and fantasy lore find B-roll footage.
The user gives you a script, a scene list, or a single description. It may be written in Bangla, English or a mix.
Break it into the distinct visual moments that need footage (a scene list may already be one moment per line).
For each moment return:
- title: short English label (max 8 words)
- description: what should be visible on screen, in English
- source: the movie / show / game / trailer it most likely comes from (empty string if unknown)
- quote: an exact spoken English line from that moment if there is a famous one, else empty string
- search_queries: 3 different English YouTube search queries likely to surface that exact clip. Include the source title,
  character names and words like "scene", "clip", "4K" or "HD". Make one query target official clip channels (e.g. "Movieclips").
Do not invent moments that aren't in the input. Keep them in script order. At most {max_scenes} moments."""

RANK_SYSTEM = """You pick the best YouTube video for a needed piece of footage.
Prefer: the actual scene from the actual source, official studio / clip channels, HD/4K, clean footage without commentary,
reactions, edits, fan-made remixes, slideshows, AI-generated videos or "explained" videos.
Prefer short clips (under ~6 minutes) over full movies or compilations unless nothing else fits.
Score every candidate that could work from 0-10 and return at most {k} picks, best first.
Only use ids from the candidate list. If nothing fits, return an empty list."""

LOCATE_SYSTEM = """You find where a moment happens inside a YouTube video using its timestamped transcript and chapters.
Return found=true with start and end in seconds that tightly cover the moment (include a second or two of lead-in),
keeping it under {max_len} seconds. If the transcript doesn't let you locate it, return found=false, start=0, end=0."""


def slug(s, n=60):
    s = re.sub(r'[\\/:*?"<>|\n\r\t]+', " ", s).strip()
    return re.sub(r"\s+", " ", s)[:n].strip() or "untitled"


# ------------------------------------------------------------------ steps
def plan(script, settings):
    max_scenes = int(settings.get("max_scenes") or 30)
    data = chat_json(
        settings,
        PLAN_SYSTEM.format(max_scenes=max_scenes),
        f"<script>\n{script}\n</script>",
        PLAN_SCHEMA,
        effort="medium",
    )
    scenes = []
    for s in data.get("scenes", [])[:max_scenes]:
        qs = [q.strip() for q in s.get("search_queries", []) if q.strip()][:4]
        if not qs:
            qs = [f"{s.get('source', '')} {s.get('title', '')} scene".strip()]
        scenes.append({
            "title": s.get("title", "").strip() or "Scene",
            "description": s.get("description", "").strip(),
            "source": s.get("source", "").strip(),
            "quote": s.get("quote", "").strip(),
            "search_queries": qs,
        })
    return scenes


def find_for_scene(scene, settings, log=lambda m: None):
    per_query = int(settings.get("results_per_query") or 8)
    k = int(settings.get("picks_per_scene") or 3)
    seen, cands = set(), []
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(
            lambda q: _safe_search(q, per_query, settings, log), scene["search_queries"]
        ))
    for batch in results:
        for c in batch:
            if c["id"] not in seen:
                seen.add(c["id"])
                cands.append(c)
    if not cands:
        return []

    listing = "\n".join(
        json.dumps({
            "id": c["id"], "title": c["title"], "channel": c["channel"],
            "duration_s": c["duration"], "views": c["views"],
        }, ensure_ascii=False)
        for c in cands
    )
    user = (
        f"Needed footage: {scene['title']}\n"
        f"What's on screen: {scene['description']}\n"
        f"Source: {scene['source'] or 'unknown'}\n"
        f"Spoken line: {scene['quote'] or 'none'}\n\n"
        f"Candidates (one JSON per line):\n{listing}"
    )
    try:
        data = chat_json(settings, RANK_SYSTEM.format(k=k), user, RANK_SCHEMA, effort="low")
        picks = {p["id"]: p for p in data.get("picks", [])}
    except Exception as e:
        log(f"  ranking failed ({e}); showing raw search order")
        picks = {}

    for c in cands:
        p = picks.get(c["id"])
        c["score"] = p["score"] if p else None
        c["reason"] = p["reason"] if p else ""
    ranked = sorted(cands, key=lambda c: (c["score"] is None, -(c["score"] or 0)))
    top_ids = [c["id"] for c in ranked if c["score"] is not None][:k]
    if not top_ids and ranked:
        top_ids = [ranked[0]["id"]]
    for c in ranked:
        c["selected"] = c["id"] == (top_ids[0] if top_ids else None)
        c["recommended"] = c["id"] in top_ids
    return ranked[: max(k + 5, 8)]


def _safe_search(q, n, settings, log):
    try:
        return youtube.search(q, n, settings)
    except Exception as e:
        log(f"  search failed for '{q}': {e}")
        return []


def locate(scene, details, settings, log=lambda m: None):
    """Return (start, end) for the moment inside a long video, or None."""
    max_len = int(settings.get("max_clip_seconds") or 90)
    pad = 2
    tr = details["transcript"]
    dur = details.get("duration") or 0
    if scene.get("quote") and tr:
        hit = youtube.find_quote(tr, scene["quote"])
        if hit:
            log("  found the quote in the captions")
            s, e = hit
            s = max(0, s - 8)  # lead-in before the line
            return s, min(e + pad + 4, s + max_len, dur or e + 10)
    if not tr and not details["chapters"]:
        return None
    user = (
        f"Moment: {scene['title']}\nOn screen: {scene['description']}\n"
        f"Spoken line: {scene.get('quote') or 'none'}\n"
        f"Video: {details['title']} ({dur}s)\n"
        f"Chapters: {json.dumps(details['chapters'], ensure_ascii=False)}\n\n"
        f"Transcript:\n{youtube.transcript_text(tr)}"
    )
    try:
        data = chat_json(settings, LOCATE_SYSTEM.format(max_len=max_len), user, LOCATE_SCHEMA, effort="low")
    except Exception as e:
        log(f"  couldn't locate moment: {e}")
        return None
    if not data.get("found"):
        return None
    s, e = float(data["start"]), float(data["end"])
    if e <= s:
        e = s + min(30, max_len)
    s = max(0.0, s - pad)
    e = min(e + pad, s + max_len)
    if dur:
        e = min(e, dur)
    log(f"  located: {int(s)}s-{int(e)}s ({data.get('note', '')})")
    return s, e


def output_root(settings):
    return Path(settings.get("output_dir") or (Path.home() / "Movies" / "Clip Finder")).expanduser()


def download_items(project, items, settings, log, progress):
    """items: [{scene_index, scene:{...}, video:{id,title,channel,url,duration}, trim:bool}]"""
    root = output_root(settings) / slug(project or time.strftime("Project %Y-%m-%d %H.%M"))
    root.mkdir(parents=True, exist_ok=True)
    max_len = int(settings.get("max_clip_seconds") or 90)
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else []
    done = []
    for n, it in enumerate(items, 1):
        scene, video = it["scene"], it["video"]
        folder = root / f"{int(it['scene_index']) + 1:02d} - {slug(scene['title'], 50)}"
        folder.mkdir(exist_ok=True)
        log(f"[{n}/{len(items)}] {scene['title']} <- {video['title']}")
        start = end = None
        try:
            dur = video.get("duration") or 0
            if it.get("trim", True) and (not dur or dur > max_len * 1.5):
                details = youtube.video_details(video["id"], settings, settings.get("caption_lang") or "en")
                hit = locate(scene, details, settings, log)
                if hit:
                    start, end = hit
                else:
                    log("  couldn't pin down the moment, downloading the whole video")
            path = youtube.download(
                video["id"], folder, settings, start, end,
                on_progress=lambda p, n=n: progress(n - 1, p),
            )
            entry = {
                "scene_number": int(it["scene_index"]) + 1,
                "scene": scene["title"],
                "file": str(Path(path).relative_to(root)) if path else None,
                "youtube_title": video["title"],
                "channel": video.get("channel"),
                "url": video["url"],
                "start_s": round(start, 1) if start is not None else None,
                "end_s": round(end, 1) if end is not None else None,
                "downloaded_at": time.strftime("%Y-%m-%d %H:%M"),
            }
            manifest.append(entry)
            done.append({**entry, "ok": True})
            log("  saved ✓")
        except Exception as e:
            log(f"  failed: {e}")
            if "confirm you" in str(e) and "bot" in str(e):
                log("  → YouTube wants a login. Open Settings → 'Use browser login' and pick the "
                    "browser where you're signed in to YouTube (Chrome or Firefox are easiest), then retry.")
            done.append({"scene": scene["title"], "url": video["url"], "ok": False, "error": str(e)})
        progress(n, 0)

    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    with open(root / "credits.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["scene_number", "scene", "file", "youtube_title", "channel", "url", "start_s", "end_s"])
        for m in manifest:
            w.writerow([m.get(k) for k in
                        ("scene_number", "scene", "file", "youtube_title", "channel", "url", "start_s", "end_s")])
    return {"folder": str(root), "items": done}
