#! python3
# Set the desktop background:
#   background          - a random picture from a configured directory
#   background <color>  - a solid color: first tried against a standard
#                          12-color palette, then against CSS3/X11 color
#                          names (e.g. "light blue", "steelblue")
#
# Configuration (in ~/.boring-stuff/BoringStuff.yml):
#   wallpaper:
#     directory: C:\Pictures\Wallpapers

import argparse
import ctypes
import os
import random
import re
import struct
import sys
import winreg
from pathlib import Path

from PIL import Image, ImageColor

from core.configuration.settings import check_folder_with_files, setting
from core.configuration.user_conf import MissingConfigError, load_config_value
from core.policy import ensure_allowed
from core.stats import record_usage

SPI_SETDESKWALLPAPER = 20

# WallpaperStyle: "6" = Fit (scale a picture to fit inside the screen,
# keeping its aspect ratio, instead of the default stretch-to-fill);
# "10" = Fill (scale to cover the screen, cropping if needed - used for
# solid colors, where cropping/scaling can't visibly distort anything).
WALLPAPER_STYLE_FIT = "6"
WALLPAPER_STYLE_FILL = "10"
TILE_WALLPAPER_OFF = "0"

# A solid color is applied as a generated image rather than through the
# legacy Control Panel\Colors registry key: modern Windows no longer honors
# that key for the actual desktop (SPI_SETDESKWALLPAPER with an empty path
# just shows black), so a real image is the only reliable way to get a flat
# color background.
BACKGROUND_COLOR_IMAGE = Path.home() / ".boring-stuff" / "background_color.bmp"

# Standard 12-color palette, as (R, G, B) tuples.
COLOR_PALETTE = {
    "red": (255, 0, 0),
    "orange": (255, 165, 0),
    "yellow": (255, 255, 0),
    "green": (0, 128, 0),
    "cyan": (0, 255, 255),
    "blue": (0, 0, 255),
    "purple": (128, 0, 128),
    "pink": (255, 192, 203),
    "brown": (165, 42, 42),
    "black": (0, 0, 0),
    "white": (255, 255, 255),
    "gray": (128, 128, 128),
}


def resolve_color(name):
    """Look up a color name's (R, G, B) tuple: first against the standard
    palette, then falling back to CSS3/X11 color names (spaces, dashes and
    underscores are stripped, so "light blue" matches "lightblue"). Returns
    None if neither matches."""
    normalized = name.strip().lower()
    if normalized in COLOR_PALETTE:
        return COLOR_PALETTE[normalized]

    css_name = re.sub(r"[\s_-]", "", normalized)
    try:
        return ImageColor.getrgb(css_name)
    except ValueError:
        return None


def is_64_windows():
    """Find out how many bits is OS."""
    return struct.calcsize("P") * 8 == 64


def get_sys_parameters_info():
    """Based on if this is 32bit or 64bit returns correct version of SystemParametersInfo function."""
    return ctypes.windll.user32.SystemParametersInfoW if is_64_windows() else ctypes.windll.user32.SystemParametersInfoA


def set_wallpaper_style(style):
    """Set the desktop WallpaperStyle in the registry (and disable tiling)."""
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, "WallpaperStyle", 0, winreg.REG_SZ, style)
        winreg.SetValueEx(key, "TileWallpaper", 0, winreg.REG_SZ, TILE_WALLPAPER_OFF)


def set_wallpaper_fit_style():
    """Set the desktop wallpaper style to "Fit" so a picture is scaled to fit
    the screen instead of being stretched."""
    set_wallpaper_style(WALLPAPER_STYLE_FIT)


def apply_wallpaper(path):
    """Set `path` as the wallpaper. Returns False (and prints why) when
    Windows refuses it."""
    sys_parameters_info = get_sys_parameters_info()
    result = sys_parameters_info(SPI_SETDESKWALLPAPER, 0, path, 3)

    # When the SPI_SETDESKWALLPAPER flag is used,
    # SystemParametersInfo returns TRUE
    # unless there is an error (like when the specified file doesn't exist).
    if not result:
        print(ctypes.WinError())
        return False
    return True


def set_solid_color_background(rgb):
    """Generate a small solid-color image and apply it as the wallpaper."""
    BACKGROUND_COLOR_IMAGE.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 32), rgb).save(BACKGROUND_COLOR_IMAGE, "BMP")

    set_wallpaper_style(WALLPAPER_STYLE_FILL)
    return apply_wallpaper(str(BACKGROUND_COLOR_IMAGE))


WALLPAPER_DIRECTORY = setting("wallpaper.directory")
validate_wallpaper_directory = check_folder_with_files  # see core/configuration/settings.py


# Picture types Windows can show as a wallpaper.
PICTURE_SUFFIXES = {".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".bmp", ".dib", ".gif", ".tif", ".tiff", ".webp"}


def pictures_in(directory):
    """The picture files directly in `directory` - never desktop.ini,
    Thumbs.db or a subfolder."""
    return sorted(
        entry.path
        for entry in os.scandir(directory)
        if entry.is_file() and os.path.splitext(entry.name)[1].lower() in PICTURE_SUFFIXES
    )


def set_random_picture_background(directory):
    """Returns False when there is no picture or Windows refuses it."""
    pictures = pictures_in(directory)
    if not pictures:
        print(f"No pictures in {directory} - add some ({', '.join(sorted(PICTURE_SUFFIXES))}).")
        return False
    wallpaper_path = random.choice(pictures)
    print(wallpaper_path)

    set_wallpaper_fit_style()
    return apply_wallpaper(wallpaper_path)


def main(argv=None):
    ensure_allowed("background")
    record_usage("background")
    parser = argparse.ArgumentParser(description="Set the desktop background")
    parser.add_argument(
        "color",
        nargs="*",
        help=(
            "solid color instead of a random picture (e.g. 'green' or 'light blue'). "
            f"Tries the standard palette first ({', '.join(sorted(COLOR_PALETTE))}); "
            "if that doesn't match, falls back to CSS3/X11 color names."
        ),
    )
    args = parser.parse_args(argv)

    if args.color:
        color_input = " ".join(args.color)
        rgb = resolve_color(color_input)
        if rgb is None:
            parser.error(
                f"unknown color '{color_input}' - not in the standard palette "
                f"({', '.join(sorted(COLOR_PALETTE))}) or a CSS3/X11 color name"
            )
        print(color_input.lower())
        if not set_solid_color_background(rgb):
            sys.exit(1)
        return

    try:
        directory = load_config_value(
            None,
            "Wallpaper directory",
            WALLPAPER_DIRECTORY.default,
            *WALLPAPER_DIRECTORY.path,
            validate=WALLPAPER_DIRECTORY.validate,
        )
    except MissingConfigError as e:
        print(e)
        sys.exit(1)

    if not set_random_picture_background(directory):
        sys.exit(1)


if __name__ == "__main__":
    main()
