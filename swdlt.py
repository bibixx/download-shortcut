"""Helper run by the "Download Video" shortcut inside a-Shell mini.

The shortcut writes this file into a-Shell's Shortcuts folder (~shortcuts) on
every run and calls it in the a-Shell terminal. Output from yt-dlp and pip
shows in the terminal; results the shortcut needs go to files in swdlt-state/,
which the shortcut reads back with `cat` (that runs without opening a-Shell):

    version.txt    installed yt-dlp version, or "not installed"
    history.txt    every version installed so far, oldest first
    rollback.txt   earlier versions to offer in Roll back, newest first
    result.txt     outcome of the last command: a file path, a message, or ERROR: ...
    log.txt        timestamped steps, to see where a run stopped

    python3 swdlt.py record          store the installed version (run after pip)
    python3 swdlt.py download URL [RANGE]
                                     download URL into swdlt-downloads/;
                                     RANGE like 1:30-2:45 or 1:30- keeps only that part

pip runs as its own terminal line between calls, so this script never starts a
nested Python.
"""

import datetime
import importlib
import importlib.metadata
import os
import shutil
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(BASE, "swdlt-state")
DOWNLOAD_DIR = "swdlt-downloads"
NOT_INSTALLED = "not installed"


def state_path(name):
    return os.path.join(STATE_DIR, name)


def write_state(name, content):
    os.makedirs(STATE_DIR, exist_ok=True)
    with open(state_path(name), "w") as f:
        f.write(content)


def log(message):
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(state_path("log.txt"), "a") as f:
            f.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")
    except OSError:
        pass


def installed_version():
    importlib.invalidate_caches()
    try:
        return importlib.metadata.version("yt-dlp")
    except importlib.metadata.PackageNotFoundError:
        return None


def read_history():
    try:
        with open(state_path("history.txt")) as f:
            return [line.strip() for line in f if line.strip()]
    except FileNotFoundError:
        return []


def cmd_record():
    version = installed_version()
    history = read_history()
    previous = history[-1] if history else None

    if version and previous != version:
        history.append(version)
        write_state("history.txt", "\n".join(history) + "\n")

    rollback = []
    for v in reversed(history):
        if v != version and v not in rollback:
            rollback.append(v)
    write_state("rollback.txt", "\n".join(rollback))
    write_state("version.txt", version or NOT_INSTALLED)

    if version is None:
        message = "yt-dlp is not installed."
    elif previous is None:
        message = f"Installed yt-dlp {version}."
    elif previous == version:
        message = f"yt-dlp {version} is already installed."
    else:
        message = f"yt-dlp {previous} → {version}.\nIf something breaks, use “Roll back yt-dlp”."
    write_state("result.txt", message)
    log("record: " + message.replace("\n", " "))
    print(message)


def parse_range(text, parse_duration):
    """"1:30-2:45" -> (90.0, 165.0); "1:30-" -> (90.0, inf). None if invalid."""
    start_text, sep, end_text = text.replace(" ", "").partition("-")
    if not sep:
        return None
    start = parse_duration(start_text) if start_text else 0.0
    end = parse_duration(end_text) if end_text else float("inf")
    if start is None or end is None or end <= start:
        return None
    return float(start), float(end)


def clean_error(e):
    message = str(e).replace("\x1b[0;31m", "").replace("\x1b[0m", "")
    return message.removeprefix("ERROR: ")


def run_ytdlp(yt_dlp, url, options):
    """Download and return the final file path, or raise."""
    with yt_dlp.YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
    downloads = (info or {}).get("requested_downloads") or []
    path = downloads[0].get("filepath") if downloads else None
    if not path or not os.path.exists(path):
        raise RuntimeError("yt-dlp finished but no file was found.")
    return path


def trim(path, start, end):
    """Cut [start, end) out of a downloaded file with ffmpeg, without re-encoding."""
    trimmed = os.path.splitext(path)[0] + "-clip.mp4"
    to = "" if end == float("inf") else f" -to {end - start}"
    status = os.system(f'ffmpeg -y -loglevel error -ss {start} -i "{path}"{to} -c copy "{trimmed}"')
    if status != 0 or not os.path.exists(trimmed):
        raise RuntimeError("ffmpeg could not cut the video.")
    os.remove(path)
    return trimmed


def cmd_download(url, time_range=""):
    log(f"download start: {url} {time_range}".rstrip())
    try:
        import yt_dlp
        from yt_dlp.utils import download_range_func, parse_duration
    except ImportError:
        write_state("result.txt", "ERROR: yt-dlp is not installed.")
        log("yt_dlp import failed")
        return

    section = None
    if time_range.strip():
        section = parse_range(time_range, parse_duration)
        if section is None:
            write_state("result.txt", f"ERROR: “{time_range}” is not a time range. Use start-end, e.g. 1:30-2:45.")
            log(f"bad range: {time_range}")
            return

    target = os.path.join(BASE, DOWNLOAD_DIR)
    shutil.rmtree(target, ignore_errors=True)
    os.makedirs(target)

    options = {
        "paths": {"home": target},
        "outtmpl": "%(title).60B-%(id)s.%(ext)s",
        "restrictfilenames": True,
        "noplaylist": True,
        # H.264 + AAC in mp4 plays in Quick Look and saves to Photos.
        "format_sort": ["vcodec:h264", "res", "acodec:m4a"],
        "merge_output_format": "mp4",
    }

    try:
        if section is None:
            path = run_ytdlp(yt_dlp, url, options)
        else:
            # Cuts land on the nearest keyframes, so the clip can start a few
            # seconds early; exact cuts would mean re-encoding on the phone.
            try:
                path = run_ytdlp(yt_dlp, url, {**options, "download_ranges": download_range_func(None, [section])})
            except Exception as e:
                # yt-dlp fetches sections through ffmpeg; if that fails,
                # download the whole video and cut it locally.
                log("section download failed, trimming locally: " + clean_error(e))
                shutil.rmtree(target, ignore_errors=True)
                os.makedirs(target)
                path = trim(run_ytdlp(yt_dlp, url, options), *section)
    except Exception as e:  # yt-dlp raises DownloadError and friends
        write_state("result.txt", "ERROR: " + clean_error(e))
        log("error: " + clean_error(e))
        return

    relative = os.path.relpath(path, BASE)
    write_state("result.txt", relative)
    log(f"finished: {relative}")


def main(argv):
    command, args = (argv[0], argv[1:]) if argv else ("", [])
    if command == "record":
        cmd_record()
    elif command == "download" and args:
        cmd_download(args[0], args[1] if len(args) > 1 else "")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
