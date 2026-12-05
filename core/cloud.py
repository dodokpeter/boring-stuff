# Shared helpers for resolving a cloud-synced destination, used by
# shared-drive, move-to, and yt's -c flag. No Google Drive API/OAuth -
# cloud.folder is just a plain local path (typically a Google Drive for
# Desktop mount); whatever sync client is watching it picks up changes on
# its own.

from pathlib import Path

from core.configuration.settings import check_existing_folder, setting
from core.configuration.user_conf import load_config_value

DEFAULT_SHARE_SUBFOLDER_NAME = setting("cloud.share").default
DEFAULT_OUTPUT_SUBFOLDER_NAME = setting("cloud.output").default

CLOUD_FOLDER = setting("cloud.folder")

validate_cloud_folder = check_existing_folder  # see core/configuration/settings.py


def load_cloud_folder():
    """Prompt for (and persist) cloud.folder - required, no default."""
    return Path(
        load_config_value(
            None,
            "Cloud folder root (e.g. your Google Drive mount path)",
            CLOUD_FOLDER.default,
            *CLOUD_FOLDER.path,
            validate=CLOUD_FOLDER.validate,
        )
    )


def load_cloud_subfolder_name(key, default):
    """Prompt for (and persist) cloud.<key> - e.g. "share"/"output" - with a
    working default, so hitting Enter just accepts it."""
    return load_config_value(None, f"Cloud '{key}' subfolder name", default, *setting(f"cloud.{key}").path)
