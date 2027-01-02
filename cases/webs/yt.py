#! python3
# yt - download YouTube videos, optionally with an audio extract and/or
# transcripts. Each URL (single video or playlist) gets its own subfolder
# under the output folder, named after its title - "<content-folder>" below
# - so it stays a well-defined, self-contained thing to move (-c) without
# ever touching sibling content already sitting in the shared output folder
# (e.g. from email-extract).
#
# yt [youtube url ...]
# download only video, into <content-folder>
#
# yt -a [youtube url ...]
# also extract an mp3 into <content-folder>/audio/
#
# yt -p [youtube playlist url]
# explicitly allow playlist download (each item still lands in the same
# per-playlist <content-folder>)
#
# yt -ten -tsk [youtube url]
# also download transcripts (repeatable -t<langcode>, e.g. English +
# Slovak here) into <content-folder>, alongside the video. A language
# that isn't available is reported by yt-dlp itself and does not abort
# the rest of the download.
#
# yt -c [youtube url]
# after a successful download, move <content-folder> to
# <cloud.folder>/<cloud.output> - a plain local path (e.g. a Google Drive
# for Desktop mount), same cloud.folder used by move-to.
# No Google Drive API/OAuth - whatever sync client is watching that path
# picks up the move on its own.
#
# Default download folder: ~/.boring-stuff/output (same local folder
# email-extract writes into - unrelated to the cloud.output config below,
# which names a *subfolder of cloud.folder*, not this local one).
#
# Configuration (in ~/.boring-stuff/BoringStuff.yml) - only prompted for
# when -c is used:
#   cloud:
#     folder: G:\My Drive\boring-stuff
#     output: output

import argparse
import shutil
import sys
from pathlib import Path

import yt_dlp

from core.batch_guard import inside_batch
from core.cloud import DEFAULT_OUTPUT_SUBFOLDER_NAME, load_cloud_folder, load_cloud_subfolder_name
from core.configuration.user_conf import MissingConfigError
from core.files import unique_path
from core.policy import ensure_allowed
from core.programs import find_program
from core.stats import record_usage

OUTPUT_FOLDER_NAME = "output"
AUDIO_SUBFOLDER_NAME = "audio"
NO_FFMPEG = "ffmpeg-not-found-on-PATH"
DEFAULT_BROWSER = "chrome"


def build_ydl_opts(output_dir, args, progress_hook):
    ydl_opts = {
        "ignoreerrors": True,
        "retries": 3,
        # Only download the single video instead of its playlist if in doubt.
        "noplaylist": not args.playlist,
        "extract_flat": False,
        "progress_hooks": [progress_hook],
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        # yt-dlp would start ffmpeg by name (the current folder first): give
        # it the full path, or a missing one so it goes on without ffmpeg.
        "ffmpeg_location": find_program("ffmpeg") or str(Path(sys.executable).parent / NO_FFMPEG),
    }

    if args.playlist:
        ydl_opts["outtmpl"] = str(output_dir / "%(playlist_title,playlist)s" / "%(playlist_index)s - %(title)s.%(ext)s")
    else:
        # Give every single video its own title-named subfolder too, so
        # <content-folder> is always a real, addressable folder - never the
        # shared output root.
        ydl_opts["outtmpl"] = str(output_dir / "%(title)s" / "%(title)s.%(ext)s")

    # YouTube needs a JavaScript runtime and yt-dlp's challenge solver to
    # offer all formats - with or without cookies.
    ydl_opts["js_runtimes"] = {"deno": {}}
    ydl_opts["remote_components"] = {"ejs:github"}

    # A queued run (batch) never uses this PC's browser logins: the queue
    # file is in the cloud folder, written by whoever can write there.
    if args.browser and not inside_batch():
        ydl_opts["cookiesfrombrowser"] = (args.browser,)

    if args.audio:
        # keepvideo=True stops FFmpegExtractAudio from deleting the source
        # video once it's pulled the mp3 out of it.
        ydl_opts["postprocessors"] = [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"},
        ]
        ydl_opts["keepvideo"] = True

    if args.transcript_langs:
        ydl_opts["writesubtitles"] = True
        ydl_opts["writeautomaticsub"] = True
        ydl_opts["subtitleslangs"] = args.transcript_langs
        ydl_opts["subtitlesformat"] = "srt"

    return ydl_opts


def download_one(url, output_dir, args):
    """Download a single URL (video or playlist) and return its resolved
    <content-folder> - derived from the first "finished" download's
    filename, since outtmpl templates are resolved internally by yt-dlp.
    Returns None if nothing was actually downloaded (e.g. every item in a
    playlist failed with ignoreerrors)."""
    finished_files = []

    def progress_hook(d):
        if d.get("status") == "finished":
            finished_files.append(d["filename"])

    ydl_opts = build_ydl_opts(output_dir, args, progress_hook)

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])

    if not finished_files:
        return None
    return Path(finished_files[0]).parent


def move_audio_files(content_folder):
    """Move any .mp3 files sitting directly in content_folder (written next
    to the video by FFmpegExtractAudio, which has no option to redirect its
    output elsewhere) into content_folder/audio/. Returns the moved paths."""
    moved = []
    for mp3_path in content_folder.glob("*.mp3"):
        audio_dir = content_folder / AUDIO_SUBFOLDER_NAME
        audio_dir.mkdir(parents=True, exist_ok=True)
        destination = audio_dir / mp3_path.name
        shutil.move(str(mp3_path), str(destination))
        moved.append(destination)
    return moved


def move_to_cloud(content_folder, cloud_root, output_subfolder_name):
    """Move content_folder (and everything under it) into
    <cloud_root>/<output_subfolder_name>/<content_folder name> via a plain
    filesystem move - no Drive API/OAuth involved."""
    destination_root = cloud_root / output_subfolder_name
    destination_root.mkdir(parents=True, exist_ok=True)
    destination = unique_path(destination_root / content_folder.name, folder=True)
    shutil.move(str(content_folder), str(destination))
    return destination


def main(argv=None):
    ensure_allowed("yt")
    record_usage("yt")
    parser = argparse.ArgumentParser(description="YouTube Downloader")
    parser.add_argument("urls", nargs="+", help="YouTube URLs")
    parser.add_argument("-a", "--audio", action="store_true", help="Also extract an mp3 into <content-folder>/audio/")
    parser.add_argument("-p", "--playlist", action="store_true", help="Explicitly allow playlist download")
    parser.add_argument(
        "-t",
        "--transcript",
        dest="transcript_langs",
        action="append",
        metavar="LANGCODE",
        help="Download a transcript in this language (repeatable, e.g. -ten -tsk)",
    )
    parser.add_argument(
        "-c", "--cloud", action="store_true", help="Move the content folder to the configured cloud folder afterward"
    )
    parser.add_argument(
        "--browser",
        help=f"Browser to take cookies from (chrome, firefox, edge; default {DEFAULT_BROWSER}) - "
        "never in a queued run (batch)",
    )
    args = parser.parse_args(argv)

    if inside_batch():
        if args.browser is not None:
            print("Not downloaded: --browser can't be used from a queued run - it never uses browser cookies.")
            sys.exit(1)
    elif args.browser is None:
        args.browser = DEFAULT_BROWSER

    cloud_root = None
    output_subfolder_name = None
    if args.cloud:
        try:
            cloud_root = load_cloud_folder()
            output_subfolder_name = load_cloud_subfolder_name("output", DEFAULT_OUTPUT_SUBFOLDER_NAME)
        except MissingConfigError as e:
            print(e)
            sys.exit(1)

        if not cloud_root.is_dir():
            print(f"Configured cloud folder is not accessible: {cloud_root}")
            sys.exit(1)

    output_dir = Path.home() / ".boring-stuff" / OUTPUT_FOLDER_NAME
    output_dir.mkdir(parents=True, exist_ok=True)

    for url in args.urls:
        print(f"Processing: {url} (Playlist: {args.playlist}, Audio: {args.audio})")
        content_folder = download_one(url, output_dir, args)
        if content_folder is None:
            print(f"  Nothing was downloaded for {url}, skipping.")
            continue

        if args.audio:
            move_audio_files(content_folder)

        if args.cloud:
            destination = move_to_cloud(content_folder, cloud_root, output_subfolder_name)
            print(f"  Moved to cloud: {destination}")


if __name__ == "__main__":
    main()
