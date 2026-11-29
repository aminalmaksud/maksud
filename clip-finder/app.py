"""Clip Finder: describe scenes, find them on YouTube, download them with yt-dlp.

Runs a small local web server and shows the UI in a native Mac window
(pywebview) or, if that isn't installed, in your default browser.
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)  # True inside the DMG-built app
HERE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
sys.path.insert(0, str(HERE))
SUPPORT = Path(os.environ.get("CLIPFINDER_HOME", Path.home() / "Library" / "Application Support" / "ClipFinder"))

# ffmpeg + deno bundled inside the app, then Homebrew (Finder gives apps a bare PATH).
os.environ["PATH"] = os.pathsep.join(
    [str(HERE / "bin"), "/opt/homebrew/bin", "/usr/local/bin", os.environ.get("PATH", "")]
)

import updater  # noqa: E402

if FROZEN:
    updater.activate(SUPPORT)  # use a newer downloaded yt-dlp if there is one

import llm  # noqa: E402
import pipeline  # noqa: E402
SETTINGS_FILE = SUPPORT / "settings.json"
DEFAULTS = {
    "provider": "ollama",            # "ollama" (local) or "claude"
    "ollama_url": "http://localhost:11434",
    "ollama_model": "qwen2.5:7b",
    "claude_api_key": "",
    "claude_model": "claude-opus-5-5",
    "output_dir": str(Path.home() / "Movies" / "Clip Finder"),
    "results_per_query": 8,
    "picks_per_scene": 3,
    "max_scenes": 30,
    "max_clip_seconds": 90,
    "max_height": 1080,
    "caption_lang": "en",
    "cookies_browser": "none",       # none / chrome / safari / firefox / brave / edge
}


def load_settings():
    s = dict(DEFAULTS)
    if SETTINGS_FILE.exists():
        try:
            s.update(json.loads(SETTINGS_FILE.read_text()))
        except Exception:
            pass
    return s


def save_settings(new):
    s = load_settings()
    s.update({k: v for k, v in new.items() if k in DEFAULTS})
    SUPPORT.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(s, indent=2))
    os.chmod(SETTINGS_FILE, 0o600)  # holds your API key
    return s


# ------------------------------------------------------------------ jobs
JOBS = {}
LOCK = threading.Lock()


def start_job(fn, *args):
    jid = uuid.uuid4().hex[:10]
    job = {"status": "running", "log": [], "result": None, "error": None, "progress": {}}
    with LOCK:
        JOBS[jid] = job

    def log(msg):
        job["log"].append(msg)

    def run():
        try:
            job["result"] = fn(job, log, *args)
            job["status"] = "done"
        except Exception as e:
            traceback.print_exc()
            job["error"] = str(e)
            job["status"] = "error"

    threading.Thread(target=run, daemon=True).start()
    return jid


def job_plan(job, log, script):
    log("Reading your script and planning scenes…")
    scenes = pipeline.plan(script, load_settings())
    log(f"Planned {len(scenes)} scene(s).")
    return {"scenes": scenes}


def job_find(job, log, scenes):
    settings = load_settings()
    out = []
    for i, sc in enumerate(scenes):
        log(f"[{i + 1}/{len(scenes)}] Searching: {sc['title']}")
        job["progress"] = {"done": i, "total": len(scenes)}
        cands = pipeline.find_for_scene(sc, settings, log)
        log(f"  {len(cands)} candidate(s)")
        out.append({"scene": sc, "candidates": cands})
    job["progress"] = {"done": len(scenes), "total": len(scenes)}
    return {"results": out}


def job_download(job, log, project, items):
    total = len(items)

    def progress(done, pct):
        job["progress"] = {"done": done, "total": total, "pct": pct}

    progress(0, 0)
    return pipeline.download_items(project, items, load_settings(), log, progress)


def job_pull(job, log, model):
    log(f"Downloading {model} into Ollama…")
    job["progress"] = {"done": 0, "total": 1, "pct": 0}

    def pct(p):
        job["progress"] = {"done": 0, "total": 1, "pct": p}

    llm.pull_model(load_settings(), model, log, pct)
    save_settings({"ollama_model": model, "provider": "ollama"})
    log("Model ready ✓")
    return {"model": model}


# ------------------------------------------------------------------ http
def environment_status():
    s = load_settings()
    models = llm.check_ollama(s)
    want = s.get("ollama_model") or ""
    return {
        "ollama_model": want,
        "ollama_model_present": bool(models) and any(m in (want, want + ":latest") for m in models),
        "ffmpeg": bool(shutil.which("ffmpeg")),
        "deno": bool(shutil.which("deno")),
        "ollama_running": models is not None,
        "ollama_models": models or [],
        "claude_key": bool(s.get("claude_api_key") or os.environ.get("ANTHROPIC_API_KEY")),
        "provider": s.get("provider"),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def _same_origin(self):
        # Block other websites from driving this local server.
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        return origin is None or origin.endswith("//" + host)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = (HERE / "static" / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/settings":
            s = load_settings()
            s["claude_api_key"] = "••••" + s["claude_api_key"][-4:] if s.get("claude_api_key") else ""
            self._json(s)
        elif self.path == "/api/status":
            self._json(environment_status())
        elif self.path.startswith("/api/job/"):
            job = JOBS.get(self.path.rsplit("/", 1)[-1])
            self._json(job or {"status": "missing"}, 200 if job else 404)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._same_origin():
            return self._json({"error": "forbidden"}, 403)
        try:
            data = self._body()
        except Exception:
            return self._json({"error": "bad json"}, 400)

        if self.path == "/api/settings":
            if str(data.get("claude_api_key", "")).startswith("••••"):
                data.pop("claude_api_key")
            save_settings(data)
            self._json({"ok": True})
        elif self.path == "/api/plan":
            script = (data.get("script") or "").strip()
            if not script:
                return self._json({"error": "Paste a script or describe a scene first."}, 400)
            self._json({"job": start_job(job_plan, script)})
        elif self.path == "/api/find":
            scenes = data.get("scenes") or []
            if not scenes:
                return self._json({"error": "No scenes to search."}, 400)
            self._json({"job": start_job(job_find, scenes)})
        elif self.path == "/api/download":
            items = data.get("items") or []
            if not items:
                return self._json({"error": "Select at least one clip."}, 400)
            self._json({"job": start_job(job_download, data.get("project") or "", items)})
        elif self.path == "/api/ollama/pull":
            model = (data.get("model") or "").strip()
            if not model:
                return self._json({"error": "Type a model name first."}, 400)
            self._json({"job": start_job(job_pull, model)})
        elif self.path == "/api/lookup":
            # Manually pasted YouTube link -> candidate card.
            import youtube
            url = (data.get("url") or "").strip()
            try:
                d = youtube.search(url, 1, load_settings()) if not _vid(url) else None
                vid = _vid(url) or (d[0]["id"] if d else None)
                if not vid:
                    raise ValueError("Not a YouTube link")
                info = youtube.video_details(vid, load_settings())
                self._json({
                    "id": vid, "title": info["title"], "channel": "", "duration": info["duration"],
                    "views": None, "url": f"https://www.youtube.com/watch?v={vid}",
                    "thumb": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
                    "score": None, "reason": "Added by you", "selected": True, "recommended": True,
                })
            except Exception as e:
                self._json({"error": str(e)}, 400)
        elif self.path == "/api/open":
            root = pipeline.output_root(load_settings()).resolve()
            target = Path(data.get("path") or root).expanduser().resolve()
            if root != target and root not in target.parents:
                return self._json({"error": "Only folders inside the output folder can be opened."}, 400)
            target.mkdir(parents=True, exist_ok=True)
            opener = "open" if sys.platform == "darwin" else "xdg-open"
            subprocess.Popen([opener, str(target)])
            self._json({"ok": True})
        else:
            self._json({"error": "not found"}, 404)


def _vid(url):
    import re
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([\w-]{11})", url)
    return m.group(1) if m else None


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def selftest():
    """Used by the DMG build to check the bundle is complete."""
    import yt_dlp.version
    report = {
        "frozen": FROZEN,
        "yt_dlp": yt_dlp.version.__version__,
        "ffmpeg": shutil.which("ffmpeg"),
        "deno": shutil.which("deno"),
        "index_html": (HERE / "static" / "index.html").exists(),
    }
    try:
        import webview  # noqa: F401
        import webview.platforms.cocoa  # noqa: F401
        report["webview"] = True
    except Exception as e:
        report["webview"] = f"missing: {e}"
    print(json.dumps(report, indent=2))
    ok = report["ffmpeg"] and report["deno"] and report["index_html"]
    ok = ok and (report["webview"] is True or sys.platform != "darwin")
    sys.exit(0 if ok else 1)


def main():
    if "--selftest" in sys.argv:
        selftest()
    if FROZEN:
        updater.update_in_background(SUPPORT)
    port = int(os.environ.get("CLIPFINDER_PORT") or free_port())
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"Clip Finder running at {url}")

    if "--browser" not in sys.argv and "--headless" not in sys.argv:
        try:
            import webview  # pywebview -> native Mac window
            webview.create_window("Clip Finder", url, width=1280, height=880, min_size=(900, 600))
            webview.start()
            return
        except ImportError:
            pass
    if "--headless" not in sys.argv:
        webbrowser.open(url)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
