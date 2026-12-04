# Download Video shortcut

An iPhone shortcut that downloads a shared video with yt-dlp, running inside
[a-Shell mini](https://apps.apple.com/app/a-shell-mini/id1543537943), then
opens it in the Quick Look preview. From there, save it to Photos or Files with
the share button. The video is deleted from a-Shell when you close the preview.

## How it runs

- yt-dlp and pip run in the a-Shell mini window. You see their output while they
  run. Then the terminal is cleared and the shortcut switches back to
  Shortcuts on its own.
- Quick checks run without opening a-Shell: reading the installed version,
  reading results and deleting files.
- The Python parts can't return output to Shortcuts from the a-Shell window,
  so the helper writes results to files in `swdlt-state/` and the shortcut reads
  them back.

## Install

1. Install a-Shell mini from the App Store and open it once.
2. AirDrop `dist/Download Video.shortcut` to the iPhone and tap **Add Shortcut**.
3. In the shortcut's details, make sure **Show in Share Sheet** is on.

On the first runs, iOS asks whether the shortcut may open a-Shell mini. Choose
**Always Allow**.

## Use

**Share a link** (from YouTube, Safari, X, …) → **Download Video**.

- The first run installs yt-dlp in the same a-Shell visit. Later runs reuse that install.
- When the download finishes, the video opens in Quick Look.
- For YouTube links it asks: **Whole video** or **Part of it…**.
  - For a part, enter a range such as `1:30-2:45`. Leave the end empty to keep the rest, as in `1:30-`.
  - Only that section is downloaded. Cuts land on the nearest keyframes, so the clip can start a few seconds early.
  - If downloading just the section fails, the helper downloads the whole video and trims it with ffmpeg on the phone.

**Run the shortcut on its own** to get a menu:

| Item | What it does |
|---|---|
| Download a link… | Asks for a URL and downloads it. |
| Version info | Shows the yt-dlp version, the shortcut version and every version installed so far. |
| Update yt-dlp | Updates to the latest version and records the old one. |
| Roll back yt-dlp | Lists the versions installed before and reinstalls the one you pick. |
| Uninstall yt-dlp | Removes yt-dlp and its plugins. The history is kept, so Roll back can still reinstall a version. |
| Delete downloaded videos | Removes leftovers from a download that didn't reach the preview. |

## Files on the phone

Everything lives in a-Shell's Shortcuts folder. In a-Shell, `cd ~shortcuts`
takes you there.

- `swdlt.py` is the helper script. The shortcut rewrites it on every run.
- `swdlt-downloads/` holds the video until you close the preview.
- `swdlt-state/` holds the shortcut's state:
  - `version.txt`: the installed yt-dlp version
  - `history.txt`: every version installed so far
  - `rollback.txt`: the versions Roll back offers
  - `result.txt`: the outcome of the last action
  - `log.txt`: a timestamped log of each step

## Rebuild

```sh
python3 build_shortcut.py
```

This writes `build/unsigned.shortcut` and signs it into `dist/` with
`shortcuts sign --mode anyone`. Edit `swdlt.py` for download behaviour, and
`build_shortcut.py` for the shortcut's actions. Bump `SHORTCUT_VERSION` when
you change either.

## If something goes wrong

- **"Download failed".** The alert shows yt-dlp's error. Each step is also in
  `~shortcuts/swdlt-state/log.txt`.
  - *"Sign in to confirm you're not a bot"* means YouTube blocked the request.
    Try again later or on another network.
- **It doesn't come back from a-Shell.** Switch back to Shortcuts yourself.
  "Wait to Return" continues the shortcut when you do.
- **A new yt-dlp version breaks a site.** Use **Roll back yt-dlp**.
- **It stops without showing the video.** In a-Shell, run
  `cat ~shortcuts/swdlt-state/log.txt`. If the log ends with `finished: …`, the
  download worked and the problem is in the shortcut's Get File or Quick Look
  step.
