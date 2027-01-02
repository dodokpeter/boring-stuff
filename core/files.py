# Shared filesystem helpers used across multiple commands.


def unique_path(path, folder=False):
    """Return `path` if it's free, otherwise the first "<stem> (N)<suffix>"
    variant that's free - same collision-avoidance scheme used by
    clipsave, email-extract, and move-to. With `folder`, `path` is for a
    folder: a dot in its name doesn't start an extension, so the number goes
    to the end ("Dr. Who (1)")."""
    if not path.exists():
        return path
    stem, suffix = (path.name, "") if folder else (path.stem, path.suffix)
    n = 1
    while True:
        candidate = path.with_name(f"{stem} ({n}){suffix}")
        if not candidate.exists():
            return candidate
        n += 1
