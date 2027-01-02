#! python3
# email-extract - create PDF files from the attachments of .msg email files.
#
# email-extract <file.msg|folder> (issue #188) works in place: the PDFs are
# created next to the emails, and the .msg files stay as they are.
#   - each PDF attachment is saved as "<.msg name>_<attachment name>.pdf"
#   - the image attachments of one email are combined into
#     "<.msg name>_images.pdf"
# On a folder, every .msg directly in it is processed (not recursively).
# Running it again creates no duplicates, and nothing is ever overwritten.
#
# email-extract without an argument processes the emails dropped (via
# drag-and-drop from Outlook into a real Explorer folder window - Outlook has
# no supported way to add a right-click item, and a taskbar/.lnk drop target
# refuses the drag) into a configured folder:
#   - a PDF attachment is saved into the output folder
#   - image attachments are saved into the output folder, and also combined
#     into one PDF
#   - a link to a .pdf in the email body is downloaded into the output folder,
#     but only after asking, unless the setting outlook.pdfLinks says otherwise
# Every output file is named "<yyyy-mm-dd> <sender name>[.ext]". Before
# writing, each piece of content is hash-checked against what's already in
# the output folder (same sender/date) so dropping the same email more than
# once doesn't produce repeat copies. Processed .msg files are moved into a
# "processed" subfolder (not deleted), renamed to
# "<yyyy-mm-dd processed> <sender name> <yyyy-mm-dd sent> <subject>.msg".
#
# Configuration (in ~/.boring-stuff/BoringStuff.yml) - prompted for and
# saved automatically on first run if missing:
#   outlook:
#     dropFolderName: emails-to-process
# and, never prompted for: outlook.pdfLinks (ask, on or off; default ask).

import argparse
import hashlib
import re
import sys
import threading
import time
import unicodedata
from datetime import datetime
from io import BytesIO
from pathlib import Path

import extract_msg
import requests
from PIL import Image, ImageOps

from cases.webs.leads_at_national import public_get
from core.configuration.settings import check_folder_name, read, setting
from core.configuration.user_conf import MissingConfigError, load_config, load_config_value
from core.console.inputs import confirm
from core.files import unique_path
from core.policy import ensure_allowed
from core.stats import record_usage

DROP_FOLDER = setting("outlook.dropFolderName")
PDF_LINKS = setting("outlook.pdfLinks")
DEFAULT_DROP_FOLDER_NAME = DROP_FOLDER.default
OUTPUT_FOLDER_NAME = "output"
PROCESSED_SUBFOLDER_NAME = "processed"

PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".bmp"}

# Longest full path of a file named after an email: Windows' 259
# characters, minus room for a " (99)" suffix.
MAX_PDF_PATH = 254
# How much of the attachment's name is kept when the .msg name is very long.
MIN_ATTACHMENT_NAME = 20

INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
# The length is limited so that the search stays fast for any body.
PDF_LINK_PATTERN = re.compile(r'https?://\S{1,2048}?\.pdf(?=[\s"\'<>)]|$)', re.IGNORECASE)
# A processed name carries the whole subject; cap it well under the
# 255-character component limit so a long subject can't block the queue. In
# a folder with a long path it gets shorter still (processed_name_length).
MAX_PROCESSED_NAME_LENGTH = 180
MIN_PROCESSED_NAME_LENGTH = 50
# The sender's name is in the name of every output file too.
MAX_SENDER_LENGTH = 100
# A .pdf link in a sender-controlled body is fetched automatically, so the
# download is bounded in size and total time, must really be a PDF, and
# (via public_get) must not lead to this PC or the local network.
MAX_PDF_DOWNLOAD_BYTES = 50 * 1024 * 1024
PDF_DOWNLOAD_DEADLINE_SECONDS = 60
# The same for all links of one email together.
MAX_PDF_LINKS = 10
EMAIL_DOWNLOAD_SECONDS = 120
LISTED_LINKS = 10


validate_drop_folder_name = check_folder_name  # see core/configuration/settings.py


def sanitize_filename_part(text):
    cleaned = INVALID_FILENAME_CHARS.sub("", text).strip()
    return cleaned or "unnamed"


def extract_sender_name(sender):
    """Pull the display name out of a "Name <email>" sender string,
    falling back to the raw value (e.g. a bare email address) if there's no
    "<...>" part."""
    if not sender:
        return "unknown-sender"
    name = sender.split("<")[0].strip().strip('"')
    return name or sender


def extract_email_identity(msg):
    """Return (sender_name, sent_date_str, subject), each already
    filesystem-sanitized - used both for output filenames and the
    processed-folder rename. A very long sender name is shortened."""
    sender_name = sanitize_filename_part(extract_sender_name(msg.sender))
    if len(sender_name) > MAX_SENDER_LENGTH:
        sender_name = sender_name[:MAX_SENDER_LENGTH].rstrip(" .") or "unnamed"
    sent_date_str = msg.date.strftime("%Y-%m-%d") if msg.date else "unknown-date"
    subject = sanitize_filename_part(msg.subject or "no-subject")
    return sender_name, sent_date_str, subject


def processed_name_length(folder):
    """How long a name in `folder` may be: the folder counts towards the
    longest path of Windows too."""
    room = MAX_PDF_PATH - len(str(folder)) - len("\\")
    return max(min(room, MAX_PROCESSED_NAME_LENGTH), MIN_PROCESSED_NAME_LENGTH)


def processed_filename(processed_date_str, sender_name, sent_date_str, subject, max_length=MAX_PROCESSED_NAME_LENGTH):
    """The name a processed .msg gets in the processed folder, truncated
    (subject first, then sender) to max_length so a long subject or sender
    name can't make the move fail."""
    prefix = f"{processed_date_str} "
    middle = f" {sent_date_str} "
    suffix = ".msg"
    room = max_length - len(prefix) - len(middle) - len(suffix)
    if len(sender_name) + len(subject) > room:
        # Cut the longer part first; if both are long, each keeps half.
        sender_name = sender_name[: max(room - len(subject), room // 2)].rstrip(" .")
        subject = subject[: max(room - len(sender_name), 0)].rstrip(" .")
    return f"{prefix}{sender_name}{middle}{subject}{suffix}"


def save_bytes_if_new(data, output_dir, base_name, suffix):
    """Write `data` to output_dir as "<base_name><suffix>" (or a
    collision-numbered variant), unless a file already there whose name
    starts with `base_name` and ends with `suffix` has the exact same
    content - in which case that existing file is reused and nothing new
    is written. This is what stops the same email (dropped more than once,
    or reprocessed) from producing repeat output files.

    Returns (path, is_new)."""
    digest = hashlib.sha256(data).hexdigest()
    for existing in output_dir.iterdir():
        if not existing.is_file():
            continue
        if not (existing.name.startswith(base_name) and existing.name.endswith(suffix)):
            continue
        if hashlib.sha256(existing.read_bytes()).hexdigest() == digest:
            return existing, False

    target = unique_path(output_dir / f"{base_name}{suffix}")
    target.write_bytes(data)
    return target, True


def classify_attachment(attachment):
    suffix = Path(attachment.getFilename() or "").suffix.lower()
    if suffix in PDF_EXTENSIONS:
        return "pdf"
    if suffix in IMAGE_EXTENSIONS:
        return "image"
    return None


def find_message_files(folder):
    return sorted(folder.glob("*.msg"))


def find_pdf_links(text):
    """Extract .pdf links, de-duplicated (preserving order) - the same
    link commonly appears more than once (e.g. in both the plain-text and
    HTML versions of a body), and there's no point downloading it twice."""
    if not text:
        return []
    return list(dict.fromkeys(PDF_LINK_PATTERN.findall(text)))


def gather_searchable_text(msg):
    """Combine the plain-text and HTML bodies into one string to scan for
    PDF links - some emails only carry an HTML body."""
    parts = []
    if msg.body:
        parts.append(msg.body)
    if msg.htmlBody:
        html = msg.htmlBody
        if isinstance(html, bytes):
            html = html.decode("utf-8", errors="ignore")
        parts.append(html)
    return "\n".join(parts)


def save_pdf_attachment(attachment, output_dir, base_name):
    return save_bytes_if_new(attachment.data, output_dir, base_name, ".pdf")


def open_as_page(source):
    """The image in `source` (a path or a file object) ready for a PDF page:
    turned the way the camera held it, and on a white background - a PDF
    page has no transparency, and dropping it can turn the page black."""
    with Image.open(source) as image:
        image = ImageOps.exif_transpose(image)
        if image.has_transparency_data:
            image = image.convert("RGBA")
            page = Image.new("RGB", image.size, "white")
            page.paste(image, mask=image.getchannel("A"))
            return page
        return image.convert("RGB")


def images_to_pdf(images):
    """One PDF with a page for each image. Its dates are fixed, because
    Pillow would write the current time - the same images must always give
    the same bytes, or a repeated run couldn't tell it already has them."""
    epoch = time.gmtime(0)
    buffer = BytesIO()
    try:
        images[0].save(buffer, format="PDF", save_all=True, append_images=images[1:], creationDate=epoch, modDate=epoch)
    finally:
        for image in images:
            image.close()
    return buffer.getvalue()


def save_images_and_build_pdf(image_attachments, output_dir, base_name):
    """Save each image attachment (deduped against existing output
    content), and also combine all of them into a single PDF (via Pillow -
    already a dependency; also deduped). Returns (image_results,
    pdf_result), each a (path, is_new) pair or list of pairs."""
    image_results = []
    for attachment in image_attachments:
        suffix = Path(attachment.getFilename() or "").suffix.lower() or ".jpg"
        image_results.append(save_bytes_if_new(attachment.data, output_dir, base_name, suffix))

    pdf_data = images_to_pdf([open_as_page(path) for path, _is_new in image_results])
    pdf_result = save_bytes_if_new(pdf_data, output_dir, base_name, ".pdf")
    return image_results, pdf_result


def fetch_pdf(url, stop):
    """The PDF at `url`, read in parts so its size can be limited. Ends early
    once `stop` is set."""
    response = public_get(url, timeout=30, stream=True)
    try:
        response.raise_for_status()
        chunks = []
        total = 0
        for chunk in response.iter_content(chunk_size=64 * 1024):
            total += len(chunk)
            if total > MAX_PDF_DOWNLOAD_BYTES:
                raise requests.exceptions.RequestException(
                    f"download of {url} is larger than {MAX_PDF_DOWNLOAD_BYTES} bytes"
                )
            chunks.append(chunk)
            if stop.is_set():
                break
    finally:
        response.close()
    data = b"".join(chunks)
    if not data.startswith(b"%PDF-"):
        raise requests.exceptions.RequestException(f"{url} did not return a PDF")
    return data


def download_pdf_link(url, output_dir, base_name, seconds=None):
    """Download a .pdf link from an email body. The link is
    sender-controlled, so: only public addresses (public_get checks the
    host and every redirect), streamed with a size cap and an overall
    deadline (`seconds`, by default PDF_DOWNLOAD_DEADLINE_SECONDS), and the
    body must start with %PDF- before it is saved as one.
    Raises requests.RequestException, which process_message_file() already
    reports and moves on from.

    The download runs in a thread, because nothing in requests limits the
    total time: timeout=30 starts again with every byte, so a server that
    drips its headers or its body could hang the run for days. A download
    that is given up ends with the program at the latest."""
    stop = threading.Event()
    outcome = {}

    def work():
        try:
            outcome["data"] = fetch_pdf(url, stop)
        except Exception as error:  # noqa: BLE001 - raised again below, in the main thread
            outcome["error"] = error

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(PDF_DOWNLOAD_DEADLINE_SECONDS if seconds is None else seconds)
    if thread.is_alive():
        stop.set()
        raise requests.exceptions.RequestException(f"download of {url} took too long")
    if "error" in outcome:
        raise outcome["error"]
    return save_bytes_if_new(outcome["data"], output_dir, base_name, ".pdf")


def report_save(path, is_new):
    if is_new:
        print(f"  Saved: {path.name}")
    else:
        print(f"  Duplicate, already saved as: {path.name}")


def without_invisible_characters(text):
    """`text` without control and other invisible characters: they can change
    what a terminal shows, or fake a file extension (a right-to-left
    override)."""
    return "".join(c for c in text if not unicodedata.category(c).startswith("C"))


def print_links(links):
    for url in links[:LISTED_LINKS]:
        print(f"    {without_invisible_characters(url)}")
    if len(links) > LISTED_LINKS:
        print(f"    ... and {len(links) - LISTED_LINKS} more")


def may_download(links, pdf_links):
    """Whether to download the links of one email, by the setting
    outlook.pdfLinks. Nothing here may touch the network: even looking up a
    host can tell the sender that the email was opened."""
    if pdf_links == "on":
        return True
    reason = None
    if pdf_links == "off":
        reason = "outlook.pdfLinks is off"
    elif sys.stdin is None or not sys.stdin.isatty():
        reason = "there is no console to ask in"
    if reason:
        print(f"  Links to PDFs, not downloaded ({reason}):")
        print_links(links)
        return False
    print("  Links to PDFs in this email:")
    print_links(links)
    print("  Opening them can tell the sender when, and from which IP address, you did.")
    which = f"the first {MAX_PDF_LINKS}" if len(links) > MAX_PDF_LINKS else "them"
    if confirm(f"  Download {which}?"):
        return True
    print("  Not downloaded.")
    return False


def download_pdf_links(links, output_dir, base_name, pdf_links):
    """Download the links of one email, if the user wants that: at most
    MAX_PDF_LINKS, in EMAIL_DOWNLOAD_SECONDS together. Skipped ones are
    listed. Returns the newly created paths."""
    if not links or not may_download(links, pdf_links):
        return []
    saved = []
    chosen, too_many = links[:MAX_PDF_LINKS], links[MAX_PDF_LINKS:]
    end = time.monotonic() + EMAIL_DOWNLOAD_SECONDS
    for number, url in enumerate(chosen):
        left = end - time.monotonic()
        if left <= 0:
            late = chosen[number:]
            print(f"  Skipped {len(late)} - the {EMAIL_DOWNLOAD_SECONDS} seconds for one email are over:")
            print_links(late)
            break
        try:
            path, is_new = download_pdf_link(url, output_dir, base_name, min(PDF_DOWNLOAD_DEADLINE_SECONDS, left))
        except requests.exceptions.RequestException as e:
            print(without_invisible_characters(f"  Could not download {url}: {e}"))
            continue
        report_save(path, is_new)
        if is_new:
            saved.append(path)
    if too_many:
        print(f"  Skipped {len(too_many)} - at most {MAX_PDF_LINKS} links are downloaded per email:")
        print_links(too_many)
    return saved


def process_message_file(msg_path, output_dir, pdf_links="ask"):
    """Extract PDFs/images/linked PDFs from one .msg file into output_dir.
    `pdf_links` is the setting outlook.pdfLinks.
    Returns (saved, sender_name, sent_date_str, subject) - `saved` is the
    list of newly-created paths (empty if there was nothing new to do;
    duplicates of existing output are reported but not included)."""
    msg = extract_msg.Message(str(msg_path))
    try:
        sender_name, sent_date_str, subject = extract_email_identity(msg)
        base_name = f"{sent_date_str} {sender_name}"

        saved = []

        pdf_attachments = [a for a in msg.attachments if classify_attachment(a) == "pdf"]
        for attachment in pdf_attachments:
            path, is_new = save_pdf_attachment(attachment, output_dir, base_name)
            report_save(path, is_new)
            if is_new:
                saved.append(path)

        image_attachments = [a for a in msg.attachments if classify_attachment(a) == "image"]
        if image_attachments:
            image_results, pdf_result = save_images_and_build_pdf(image_attachments, output_dir, base_name)
            for path, is_new in image_results:
                report_save(path, is_new)
                if is_new:
                    saved.append(path)
            report_save(*pdf_result)
            if pdf_result[1]:
                saved.append(pdf_result[0])

        saved += download_pdf_links(find_pdf_links(gather_searchable_text(msg)), output_dir, base_name, pdf_links)
        return saved, sender_name, sent_date_str, subject
    finally:
        msg.close()


# --- in place: PDFs next to the emails (issue #188) --------------------------


def attachment_stem(attachment):
    """The attachment's file name without its folder and extension. The name
    comes from the sender, so nothing in it may lead to another folder, and
    invisible characters (a right-to-left override can fake an extension)
    are dropped."""
    name = re.split(r"[\\/]", attachment.getFilename() or "")[-1]
    name = without_invisible_characters(name)
    return sanitize_filename_part(name.rpartition(".")[0]).rstrip(". ") or "unnamed"


def pdf_path_for(msg_path, name):
    """<folder of the .msg>/<.msg name>_<name>.pdf, shortened if the full
    path would be too long for Windows - the attachment's name first."""
    room = max(MAX_PDF_PATH - len(str(msg_path.parent)) - len("\\_.pdf"), 2 * MIN_ATTACHMENT_NAME)
    msg_name = msg_path.stem
    name = name[: max(room - len(msg_name), MIN_ATTACHMENT_NAME)].rstrip(". ")
    msg_name = msg_name[: room - len(name)]
    return msg_path.with_name(f"{msg_name}_{name}.pdf")


def save_without_overwriting(data, target):
    """Write `data` to `target`, or to its first free "(N)" variant. If one
    of those already has exactly this content, nothing is written. Returns
    (path, is_new). Creating the file fails if it exists, so two runs at once
    (Explorer starts one per selected file) can't overwrite each other."""
    candidate = target
    number = 0
    while True:
        try:
            file = open(candidate, "xb")
        except FileExistsError:
            if candidate.is_file() and candidate.read_bytes() == data:
                return candidate, False
            number += 1
            candidate = target.with_name(f"{target.stem} ({number}){target.suffix}")
            continue
        try:
            with file:
                file.write(data)
        except OSError:
            candidate.unlink(missing_ok=True)  # don't leave half a PDF behind
            raise
        return candidate, True


def attachment_data(attachment):
    data = attachment.data
    if not isinstance(data, bytes):
        raise ValueError("the attachment has no file content")
    return data


def extract_next_to(msg_path):
    """Create the PDFs of one .msg next to it. Returns (created, existing,
    errors) - paths, paths and messages. One bad attachment doesn't stop the
    others."""
    created, existing, errors = [], [], []

    def save(data, name):
        path, is_new = save_without_overwriting(data, pdf_path_for(msg_path, name))
        (created if is_new else existing).append(path)
        print(f"  Saved: {path.name}" if is_new else f"  Already there: {path.name}")

    def failed(what, error):
        errors.append(f"{what}: {error}")
        print(f"  Failed: {what} ({error})")

    msg = extract_msg.Message(str(msg_path))
    try:
        images = []
        for attachment in msg.attachments:
            kind = classify_attachment(attachment)
            if kind is None:
                continue
            name = attachment_stem(attachment)
            try:
                data = attachment_data(attachment)
                if kind == "pdf":
                    save(data, name)
                else:
                    images.append(open_as_page(BytesIO(data)))
            except Exception as error:  # noqa: BLE001 - whatever the sender attached, go on with the rest
                failed(name, error)
        if images:
            try:
                save(images_to_pdf(images), "images")
            except Exception as error:  # noqa: BLE001
                failed("images", error)
    finally:
        msg.close()
    return created, existing, errors


def extract_in_place(source):
    """Create PDFs next to one .msg, or next to every .msg in a folder.
    Returns whether everything worked."""
    if source.is_dir():
        message_files = sorted(p for p in source.iterdir() if p.is_file() and p.suffix.lower() == ".msg")
    elif source.suffix.lower() == ".msg":
        message_files = [source]
    else:
        print(f"'{source}' is not a .msg file.")
        return False
    if not message_files:
        print(f"No .msg files found in {source}")
        return True

    created_count = existing_count = 0
    empty, failed = [], []
    for msg_path in message_files:
        print(f"Processing: {msg_path.name}")
        try:
            created, existing, errors = extract_next_to(msg_path)
        except Exception as error:  # noqa: BLE001 - one bad .msg shouldn't stop the rest of the batch
            print(f"  Failed: {error}")
            failed.append(msg_path.name)
            continue
        created_count += len(created)
        existing_count += len(existing)
        if errors:
            failed.append(msg_path.name)
        elif not created and not existing:
            print("  No PDF or image attachment.")
            empty.append(msg_path.name)

    print()
    print(f"Emails: {len(message_files)}. PDFs created: {created_count}, already there: {existing_count}.")
    for title, names in (("Without a PDF or image attachment", empty), ("Failed", failed)):
        if names:
            print(f"{title}: {len(names)}")
            for name in names:
                print(f"  {name}")
    print(f"Folder: {source if source.is_dir() else source.parent}")
    return not failed


def pdf_links_setting():
    """outlook.pdfLinks: ask, on or off. Anything else (edited by hand)
    warns, and the command asks."""
    value = read(load_config(None), PDF_LINKS.key)
    try:
        PDF_LINKS.validate(value)
    except ValueError as error:
        print(f"Warning: {PDF_LINKS.key}: {error} Using {PDF_LINKS.default}.")
        return PDF_LINKS.default
    return str(value).strip().lower()


def main(argv=None):
    ensure_allowed("email-extract")
    record_usage("email-extract")
    parser = argparse.ArgumentParser(description="Create PDF files from the attachments of .msg email files")
    parser.add_argument(
        "path",
        nargs="?",
        help="a .msg file, or a folder with .msg files - the PDFs are created next to them "
        "(without it: process the emails in the configured drop folder)",
    )
    args = parser.parse_args(argv)

    if args.path:
        source = Path(args.path).resolve()
        if not source.exists():
            print(f"'{source}' does not exist.")
            sys.exit(1)
        if not extract_in_place(source):
            sys.exit(1)
        return

    try:
        folder_name = load_config_value(
            None,
            "Emails-to-process folder name (inside ~/.boring-stuff)",
            DROP_FOLDER.default,
            *DROP_FOLDER.path,
            validate=DROP_FOLDER.validate,
        )
        pdf_links = pdf_links_setting()
    except MissingConfigError as e:
        print(e)
        sys.exit(1)

    boring_stuff_dir = (Path.home() / ".boring-stuff").resolve()
    drop_dir = boring_stuff_dir / folder_name
    output_dir = boring_stuff_dir / OUTPUT_FOLDER_NAME
    processed_dir = drop_dir / PROCESSED_SUBFOLDER_NAME

    drop_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)

    print(f"Drop folder:      {drop_dir}")
    print(f"Output folder:    {output_dir}")
    print(f"Processed folder: {processed_dir}")
    print()

    message_files = find_message_files(drop_dir)
    if not message_files:
        print(f"No .msg files found in {drop_dir}")
        return

    for msg_path in message_files:
        print(f"Processing: {msg_path.name}")
        try:
            saved, sender_name, sent_date_str, subject = process_message_file(msg_path, output_dir, pdf_links)
        except Exception as e:  # noqa: BLE001 - one bad .msg shouldn't stop the rest of the batch
            print(f"  Failed to process {msg_path.name}: {e}")
            continue

        if not saved:
            print("  Nothing new to extract.")

        processed_date_str = datetime.now().strftime("%Y-%m-%d")
        processed_name = processed_filename(
            processed_date_str, sender_name, sent_date_str, subject, processed_name_length(processed_dir)
        )
        target = unique_path(processed_dir / processed_name)
        try:
            # Not shutil.move: if another program has the email open, that
            # copies it, can't delete the original, and so adds a copy on
            # every run. The processed folder is inside the drop folder.
            msg_path.rename(target)
        except OSError as e:
            # Left in the drop folder for the next run; the rest of the
            # queue still gets processed instead of stopping here.
            print(f"  Could not move {msg_path.name} to {target}: {e}")
            continue
        print(f"  Moved to: {target}")

    print()
    print(f"Extracted files are in: {output_dir}")


if __name__ == "__main__":
    main()
