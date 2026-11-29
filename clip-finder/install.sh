#!/bin/bash
# Clip Finder installer for macOS.
# Run it from Terminal:   bash install.sh
# Re-run it any time to update (YouTube changes often; this updates yt-dlp too).
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
SUPPORT="$HOME/Library/Application Support/ClipFinder"
APP_DIR="/Applications"
[ -w "$APP_DIR" ] || APP_DIR="$HOME/Applications"
APP="$APP_DIR/Clip Finder.app"

say() { printf "\n\033[1;33m==>\033[0m %s\n" "$1"; }

if [ "$(uname)" != "Darwin" ]; then
  echo "This installer is for macOS. On other systems run: pip install -r requirements.txt && python3 app.py --browser"
  exit 1
fi

if ! command -v brew >/dev/null 2>&1; then
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
fi
if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew is needed to install ffmpeg. Install it from https://brew.sh then run this script again."
  exit 1
fi

say "Installing tools (python, ffmpeg for cutting/merging video, deno which yt-dlp needs for YouTube)…"
for pkg in python@3.12 ffmpeg deno; do
  brew list "$pkg" >/dev/null 2>&1 || brew install "$pkg"
done
PY="$(brew --prefix)/bin/python3.12"

say "Copying app files…"
mkdir -p "$SUPPORT/app/static"
cp "$SRC"/app.py "$SRC"/updater.py "$SRC"/llm.py "$SRC"/pipeline.py "$SRC"/youtube.py "$SRC"/requirements.txt "$SUPPORT/app/"
cp "$SRC"/static/index.html "$SUPPORT/app/static/"

say "Setting up Python environment…"
[ -x "$SUPPORT/venv/bin/python" ] || "$PY" -m venv "$SUPPORT/venv"
"$SUPPORT/venv/bin/pip" install -q --upgrade pip
"$SUPPORT/venv/bin/pip" install -q --upgrade -r "$SUPPORT/app/requirements.txt"
"$SUPPORT/venv/bin/pip" install -q --upgrade pywebview \
  || echo "(Native window library failed to install — the app will open in your browser instead.)"
date +%s > "$SUPPORT/.last_update"

say "Building $APP …"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Clip Finder</string>
  <key>CFBundleDisplayName</key><string>Clip Finder</string>
  <key>CFBundleIdentifier</key><string>local.clipfinder</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleExecutable</key><string>ClipFinder</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
cat > "$APP/Contents/MacOS/ClipFinder" <<'LAUNCH'
#!/bin/bash
# Apps opened from Finder get a bare PATH; add Homebrew so ffmpeg/deno/ollama are found.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
SUPPORT="$HOME/Library/Application Support/ClipFinder"
# Keep yt-dlp fresh (weekly, in the background) — YouTube breaks old versions.
LAST=$(cat "$SUPPORT/.last_update" 2>/dev/null || echo 0)
if [ $(( $(date +%s) - LAST )) -gt 604800 ]; then
  ( "$SUPPORT/venv/bin/pip" install -q --upgrade "yt-dlp[default]" && date +%s > "$SUPPORT/.last_update" ) \
    >> "$SUPPORT/update.log" 2>&1 &
fi
exec "$SUPPORT/venv/bin/python" "$SUPPORT/app/app.py" >> "$SUPPORT/clipfinder.log" 2>&1
LAUNCH
chmod +x "$APP/Contents/MacOS/ClipFinder"

if [ -f "$SRC/icon.icns" ]; then
  cp "$SRC/icon.icns" "$APP/Contents/Resources/AppIcon.icns"
  /usr/libexec/PlistBuddy -c "Add :CFBundleIconFile string AppIcon" "$APP/Contents/Info.plist" || true
fi

say "Local AI (optional, free)"
if command -v ollama >/dev/null 2>&1; then
  echo "Ollama found. Downloading the default model (qwen2.5:7b, ~4.7 GB) if you don't have it…"
  ollama list 2>/dev/null | grep -q "qwen2.5:7b" || ollama pull qwen2.5:7b || true
else
  echo "Ollama isn't installed. Either:"
  echo "  • install it for free local AI:  brew install --cask ollama   then: ollama pull qwen2.5:7b"
  echo "  • or open Clip Finder → Settings and choose Claude API with your API key."
fi

say "Done! Open 'Clip Finder' from $APP_DIR (or Spotlight)."
echo "Clips are saved to ~/Movies/Clip Finder/<project>/ by default."
