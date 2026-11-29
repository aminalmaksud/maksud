# Clip Finder

A Mac app that turns a script (Bangla or English), a scene list, or a single scene description into downloaded YouTube clips.

1. **Plan:** AI reads your script, splits it into visual moments, and writes YouTube searches for each one.
2. **Find:** [yt-dlp](https://github.com/yt-dlp/yt-dlp) searches YouTube. The AI scores the results (official clip channels and clean HD footage rank higher; reactions, edits and "explained" videos rank lower) and pre-selects the best one. You can toggle picks or paste your own link.
3. **Download:** yt-dlp saves each clip as mp4. For long videos the app reads the captions to find the exact moment (by matching the spoken line, or by having the AI read the timestamped transcript) and downloads only that part.

Output goes to `~/Movies/Clip Finder/<project>/NN - scene/…mp4`, along with `credits.csv` and `manifest.json` that list every source link and timestamp (useful for video credits).

## Install (on your Mac)

**Easy way (DMG):** download `ClipFinder.dmg` from the repo's **Releases → "Clip Finder (latest build)"**. Open it and drag *Clip Finder* to *Applications*. ffmpeg, deno and yt-dlp are all built in, and yt-dlp updates itself weekly.
The app isn't signed with a paid Apple Developer ID, so the first time you open it macOS will block it. To allow it, go to **System Settings → Privacy & Security**, scroll down and click **Open Anyway**. You only have to do this once.
The DMG is built automatically by `.github/workflows/clip-finder-dmg.yml` on a GitHub Mac (Apple Silicon) every time this folder changes.

**Developer way (Terminal):**

```bash
git clone <this repo> && cd maksud/clip-finder
bash install.sh
```

The installer uses Homebrew to install Python, `ffmpeg` (for cutting and merging) and `deno` (yt-dlp needs it for YouTube). It then builds **`/Applications/Clip Finder.app`**. Open the app from Launchpad or Spotlight. To update, run `install.sh` again. yt-dlp also updates itself weekly in the background.

## Choosing the AI

| | Local (Ollama) | Claude API |
|---|---|---|
| Cost | Free | Pay per use (a script costs a few cents) |
| Privacy | Everything stays on your Mac | Script text is sent to Anthropic |
| Bangla scripts | OK with `qwen2.5:7b`; better with `qwen2.5:14b` if you have 16 GB+ RAM | Best |
| Setup | Install the free Ollama app (ollama.com), then Settings → Download model | Paste an API key in Settings |
| Size | qwen2.5:3b = 1.9 GB, qwen2.5:7b = 4.7 GB (recommended, 16 GB RAM), qwen2.5:14b = 9 GB | nothing to download |

You can switch between them at any time in **Settings**. If a scene list is already clear, **Use each line as a scene** skips the AI planning step completely.

## Troubleshooting

- **"Sign in to confirm you're not a bot"**: in Settings, set *Use browser login* to the browser where you're logged in to YouTube.
- **A download suddenly fails**: YouTube changed something. Run `bash install.sh` again to get the latest yt-dlp.
- **Logs**: `~/Library/Application Support/ClipFinder/clipfinder.log`
- **Run without the app bundle**: `pip install -r requirements.txt && python3 app.py --browser`

## A note on copyright

Downloading from YouTube can go against YouTube's Terms of Service, and using clips in your own videos depends on fair use (commentary, criticism, review). Keep clips short and add your own commentary. `credits.csv` helps you credit the sources.
