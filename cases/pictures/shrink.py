#! python3
# shrink - make a smaller copy of a photo or a video for sharing by email or
# chat, next to the original: photo.jpg -> photo_small.jpg (issue #76).
#
# shrink <file>    the original is never touched
#
# Pictures (jpg, jpeg, png, webp, heic): the longest side is scaled down to
# shrink.max_side (never up), turned the way EXIF orientation says, and
# saved as JPEG at shrink.jpeg_quality. A picture with transparency stays
# PNG, so its background isn't lost.
# Videos (mp4, mov): ffmpeg, at most 1280 px on the longest side, H.264
# (-crf 28) and AAC audio, saved as .mp4.

import argparse
import subprocess
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from core.configuration.settings import read, setting
from core.configuration.user_conf import load_config
from core.files import unique_path
from core.policy import ensure_allowed
from core.programs import find_program
from core.stats import record_usage

IMAGE_EXTENSIONS = [".jpg", ".jpeg", ".png", ".webp", ".heic"]
VIDEO_EXTENSIONS = [".mp4", ".mov"]
SUFFIX = "_small"
VIDEO_MAX_SIDE = 1280
VIDEO_CRF = 28


def shrink_setting(key):
    """shrink.* are optional preferences: a missing key is its default, and
    a value that fails its check (edited by hand) warns and uses it too."""
    value = read(load_config(None), key)
    try:
        setting(key).validate(value)
    except ValueError as error:
        default = setting(key).default
        print(f"Warning: {key}: {error} Using {default}.")
        return default
    return value


def size_text(size):
    """12.4 MB, 950 KB, 300 B"""
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MB"
    if size >= 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size} B"


def report(original, result):
    """'12.4 MB -> 0.9 MB (-93 %)', and a note when it isn't smaller."""
    before, after = original.stat().st_size, result.stat().st_size
    change = round((after - before) * 100 / before) if before else 0
    line = f"{size_text(before)} -> {size_text(after)} ({change:+d} %)"
    if after >= before:
        line += f"\nThe copy is not smaller than the original - both are kept: {result.name}"
    return line


def has_transparency(image):
    if image.mode in ("RGBA", "LA"):
        return image.getchannel("A").getextrema()[0] < 255
    return image.mode == "P" and "transparency" in image.info


def register_heif():
    """HEIC (iPhone photos) needs pillow-heif's opener."""
    try:
        from pillow_heif import register_heif_opener
    except ImportError:  # pragma: no cover - a dependency, normally installed
        return
    register_heif_opener()


def shrink_image(path, max_side, quality):
    """Write the smaller copy of picture `path` and return its path."""
    register_heif()
    with Image.open(path) as opened:
        image = ImageOps.exif_transpose(opened)  # turned as the camera meant it
        image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)  # never upscales
        if has_transparency(image):
            target = unique_path(path.with_name(f"{path.stem}{SUFFIX}.png"))
            image.save(target, "PNG", optimize=True)
            return target
        target = unique_path(path.with_name(f"{path.stem}{SUFFIX}.jpg"))
        # Pillow writes a profile only when it's passed: without it an iPhone's
        # Display P3 photo looks dull. A CMYK or greyscale profile doesn't fit
        # the converted RGB pixels, so only an RGB one is kept.
        icc = image.info.get("icc_profile") if image.mode in ("RGB", "RGBA") else None
        image.convert("RGB").save(target, "JPEG", quality=quality, optimize=True, progressive=True, icc_profile=icc)
        return target


def video_command(path, target, ffmpeg="ffmpeg"):
    longest = VIDEO_MAX_SIDE
    scale = f"scale='if(gte(iw,ih),min({longest},iw),-2)':'if(gte(iw,ih),-2,min({longest},ih))'"
    return [
        ffmpeg,
        "-y",
        "-i",
        str(path),
        "-vf",
        scale,
        "-c:v",
        "libx264",
        "-crf",
        str(VIDEO_CRF),
        "-preset",
        "medium",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        str(target),
    ]


def shrink_video(path, run=subprocess.run):
    """Write the smaller copy of video `path` with ffmpeg and return its path."""
    ffmpeg = find_program("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError("ffmpeg was not found on PATH - install it (winget install Gyan.FFmpeg).")
    target = unique_path(path.with_name(f"{path.stem}{SUFFIX}.mp4"))
    try:
        run(video_command(path, target, ffmpeg), check=True)
    except subprocess.CalledProcessError as error:
        target.unlink(missing_ok=True)
        raise RuntimeError(f"ffmpeg failed (exit code {error.returncode}).") from error
    except BaseException:  # Ctrl+C, a closed console: no half-written copy left behind
        target.unlink(missing_ok=True)
        raise
    return target


def shrink(path):
    """Make the smaller copy of `path`; returns its path."""
    extension = path.suffix.lower()
    if extension in IMAGE_EXTENSIONS:
        return shrink_image(path, shrink_setting("shrink.max_side"), shrink_setting("shrink.jpeg_quality"))
    if extension in VIDEO_EXTENSIONS:
        return shrink_video(path)
    supported = ", ".join(e.lstrip(".") for e in IMAGE_EXTENSIONS + VIDEO_EXTENSIONS)
    raise ValueError(f"'{path.suffix}' is not supported - shrink takes: {supported}")


def main(argv=None):
    ensure_allowed("shrink")
    record_usage("shrink")
    parser = argparse.ArgumentParser(description="Make a smaller copy of a photo or a video for sharing")
    parser.add_argument("path", nargs="+", help="a picture (jpg, png, webp, heic) or a video (mp4, mov)")
    args = parser.parse_args(argv)
    path = Path(" ".join(args.path))

    if not path.is_file():
        print(f"'{path}' is not a file.")
        return 1
    try:
        result = shrink(path)
    except Image.DecompressionBombError:
        print(f"Not shrunk: the picture is bigger than {2 * Image.MAX_IMAGE_PIXELS / 1e6:.0f} megapixels.")
        return 1
    except (ValueError, RuntimeError, UnidentifiedImageError, OSError) as error:
        print(f"Not shrunk: {error}")
        return 1
    print(f"{result.name}: {report(path, result)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
