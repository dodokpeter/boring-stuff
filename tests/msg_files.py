"""Builds real .msg files for tests, so extract_msg itself is exercised."""

import struct
from datetime import UTC, datetime

from extract_msg import OleWriter

PT_LONG, PT_SYSTIME, PT_UNICODE, PT_BINARY = 0x0003, 0x0040, 0x001F, 0x0102
MESSAGE_FLAGS, CLIENT_SUBMIT_TIME, ATTACH_METHOD = 0x0E07, 0x0039, 0x3705
MSGFLAG_UNSENT = 0x8
FILETIME_EPOCH = datetime(1601, 1, 1, tzinfo=UTC)


def _prop(prop_id, prop_type, value):
    return struct.pack("<HHI", prop_type, prop_id, 6) + value


def _long(value):
    return struct.pack("<ii", value, 0)


def write_msg(path, sent=None, attachments=()):
    """A minimal .msg: `sent` is an aware datetime (None = a draft),
    `attachments` a list of (file name, bytes)."""
    writer = OleWriter()
    properties = _prop(MESSAGE_FLAGS, PT_LONG, _long(0 if sent else MSGFLAG_UNSENT))
    if sent:
        ticks = int((sent - FILETIME_EPOCH).total_seconds()) * 10_000_000
        properties += _prop(CLIENT_SUBMIT_TIME, PT_SYSTIME, struct.pack("<Q", ticks))
    header = struct.pack("<8xIIII8x", 0, len(attachments), 0, len(attachments))
    writer.addEntry("__properties_version1.0", header + properties)
    writer.addEntry("__substg1.0_001A001F", "IPM.Note".encode("utf-16-le"))
    writer.addEntry("__nameid_version1.0", storage=True)
    for stream in ("00020102", "00030102", "00040102"):
        writer.addEntry(f"__nameid_version1.0/__substg1.0_{stream}", b"")
    for number, (name, data) in enumerate(attachments):
        folder = f"__attach_version1.0_#{number:08X}"
        writer.addEntry(folder, storage=True)
        encoded = name.encode("utf-16-le")
        entries = _prop(ATTACH_METHOD, PT_LONG, _long(1))
        entries += _prop(0x3707, PT_UNICODE, struct.pack("<II", len(encoded) + 2, 0))
        entries += _prop(0x3701, PT_BINARY, struct.pack("<II", len(data), 0))
        writer.addEntry(f"{folder}/__properties_version1.0", b"\0" * 8 + entries)
        writer.addEntry(f"{folder}/__substg1.0_3707001F", encoded)
        writer.addEntry(f"{folder}/__substg1.0_37010102", data)
    writer.write(str(path))
    return path
