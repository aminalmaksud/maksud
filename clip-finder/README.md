# Clip Finder

A Mac app that turns a script (Bangla or English), a scene list, or a single scene description into downloaded YouTube clips.

1. **Plan:** AI reads your script, splits it into visual moments, and writes YouTube searches for each one.
2. **Find:** [yt-dlp](https://github.com/yt-dlp/yt-dlp) searches YouTube. The AI scores the results (official clip channels and clean HD footage rank higher; reactions, edits and "explained" videos rank lower) and pre-selects the best one. You can toggle picks or paste your own link.
3. **Download:** yt-dlp saves each clip as mp4. For long videos the app reads the captions to find the exact moment (by matching the spoken line, or by having the AI read the timestamped transcript) and downloads only that part.

Output goes to `~/Movies/Clip Finder/<project>/NN - scene/…mp4`, along with `credits.csv` and `manifest.json` that list every source link and timestamp (useful for video credits).

## Install (on your Mac)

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
| Setup | `brew install --cask ollama` then `ollama pull qwen2.5:7b` | Paste an API key in Settings |

You can switch between them at any time in **Settings**. If a scene list is already clear, **Use each line as a scene** skips the AI planning step completely.

## Troubleshooting

- **"Sign in to confirm you're not a bot"**: in Settings, set *Use browser login* to the browser where you're logged in to YouTube.
- **A download suddenly fails**: YouTube changed something. Run `bash install.sh` again to get the latest yt-dlp.
- **Logs**: `~/Library/Application Support/ClipFinder/clipfinder.log`
- **Run without the app bundle**: `pip install -r requirements.txt && python3 app.py --browser`

## A note on copyright

Downloading from YouTube can go against YouTube's Terms of Service, and using clips in your own videos depends on fair use (commentary, criticism, review). Keep clips short and add your own commentary. `credits.csv` helps you credit the sources.
