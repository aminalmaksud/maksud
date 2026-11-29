"""Keeps yt-dlp fresh inside the packaged (DMG) app.

YouTube changes often and old yt-dlp versions stop working, but a packaged
app can't `pip install`. So once a week we fetch the latest yt-dlp wheels
from PyPI (pure Python), verify their checksums, and unpack them into
~/Library/Application Support/ClipFinder/pylib. That folder is put first on
sys.path at startup, so the next launch uses the new version.
"""
import hashlib
import io
import json
import shutil
import sys
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

PACKAGES = {"yt-dlp": "yt_dlp", "yt-dlp-ejs": "yt_dlp_ejs"}
WEEK = 7 * 86400


def activate(support):
    lib = Path(support) / "pylib"
    if (lib / "yt_dlp").is_dir() and (lib / "versions.json").exists():
        sys.path.insert(0, str(lib))


def update_in_background(support, log=print):
    threading.Thread(target=_update, args=(Path(support), log), daemon=True).start()


def _fetch_json(url):
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.load(r)


def _update(support, log):
    lib = support / "pylib"
    stamp = support / ".ytdlp_checked"
    try:
        if stamp.exists() and time.time() - stamp.stat().st_mtime < WEEK:
            return
        support.mkdir(parents=True, exist_ok=True)
        vfile = lib / "versions.json"
        have = json.loads(vfile.read_text()) if vfile.exists() else {}
        if not have:
            from yt_dlp.version import __version__ as bundled
            have = {"yt-dlp": bundled}

        latest = {d: _fetch_json(f"https://pypi.org/pypi/{d}/json") for d in PACKAGES}
        if all(have.get(d) == latest[d]["info"]["version"] for d in PACKAGES):
            stamp.touch()
            return

        tmp = support / "pylib.new"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        for dist, mod in PACKAGES.items():
            wheel = next(
                u for u in latest[dist]["urls"]
                if u["packagetype"] == "bdist_wheel" and u["filename"].endswith("-none-any.whl")
            )
            with urllib.request.urlopen(wheel["url"], timeout=180) as r:
                data = r.read()
            if hashlib.sha256(data).hexdigest() != wheel["digests"]["sha256"]:
                raise RuntimeError(f"checksum mismatch for {wheel['filename']}")
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for name in z.namelist():
                    if name.startswith(mod + "/"):
                        z.extract(name, tmp)
        (tmp / "versions.json").write_text(
            json.dumps({d: latest[d]["info"]["version"] for d in PACKAGES})
        )
        old = support / "pylib.old"
        shutil.rmtree(old, ignore_errors=True)
        if lib.exists():
            lib.rename(old)
        tmp.rename(lib)
        shutil.rmtree(old, ignore_errors=True)
        stamp.touch()
        log(f"Updated yt-dlp to {latest['yt-dlp']['info']['version']} (used from next launch)")
    except Exception as e:
        log(f"yt-dlp update check failed: {e}")
