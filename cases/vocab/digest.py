#! python3
# vocab-digest - email the vocabulary picked in translate (issue #125): one
# email per language (vocab.languages - English, German, Italian by default),
# through Outlook, to me.vocab-summary-email. A language with no new picks gets no email; with
# no new picks at all nothing is sent.
#
# vocab-digest          show what is waiting and whether the morning task is set up
# vocab-digest --now    send it now
# vocab-digest --fill-levels   ask Claude for the CEFR level of words saved without one
#
# Each morning Windows Task Scheduler runs it (set up by boring-setup vocab,
# see schedule.py), and again on every logon and unlock: those runs do
# nothing before vocab.digestTime or once today's run has finished, so the
# words go out once a day even when the PC slept through the morning. Sent
# picks are marked sent; a pick whose email failed waits for the next run,
# and the day's run counts as finished only when nothing failed. Each email
# lists the words at my level in that language (vocab.levels) and one above
# first (issue #140).
#
# Per language (issue #145): with vocab.<code>.folder set, the words are also
# saved there as YYYY-MM-DD_words_from_pc.md - a second run that day appends
# its new words to the same file. me.vocab-summary-email.<code> (a key of its
# own under me:) sends that language somewhere else, or nowhere with "off".

import argparse
import html
import re
import sys
import traceback
from datetime import date, datetime, time
from pathlib import Path

from cases.vocab.levels import ordered
from cases.vocab.vocabulary import (
    examples,
    languages,
    levels,
    mark_sent,
    read_picks,
    saved_config,
    saved_value,
    unsent,
)
from core.configuration.user_conf import config_directory
from core.policy import ensure_allowed, is_allowed
from core.stats import record_usage

LOG_NAME = "vocab-digest.log"
LAST_RUN_NAME = "vocab-digest-last-run.txt"  # the day the scheduled run last finished
FOLDER_LANGUAGES = ("en", "de", "it")  # registered as vocab.<code>.folder
FILE_NAME = "{today:%Y-%m-%d}_words_from_pc.md"
OFF = "off"


def subject(language, today):
    return f"Slovíčka - {languages().get(language, language)} - {today.day}. {today.month}. {today.year}"


def headword(pick):
    """'der Tisch' - the base form with its article."""
    article = pick.get("article", "")
    base = pick.get("base", "")
    if not article:
        return base
    return f"{article}{base}" if article.endswith("'") else f"{article} {base}"


def details(pick):
    parts = [pick.get("level", ""), pick.get("part_of_speech", "")]
    if pick.get("plural"):
        parts.append(f"pl. {pick['plural']}")
    return ", ".join(part for part in parts if part)


def marked(text, word, start, end, escape=str):
    """`text` with the first `word` in it (any case) put between start and
    end, each piece escaped for its format by `escape`. The word is found in
    the raw text, so it never lands inside an escape ("&amp;", issue #150).
    A whole word wins over the same letters inside a longer one ("Tisch",
    not "Tischler"); only without a whole word is a part of one marked."""
    found = None
    if word:
        found = re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text, re.IGNORECASE)
        found = found or re.search(re.escape(word), text, re.IGNORECASE)
    if not found:
        return escape(text)
    before, match, after = text[: found.start()], found.group(0), text[found.end() :]
    return f"{escape(before)}{start}{escape(match)}{end}{escape(after)}"


def intro(language, picks):
    """'3 slová, tvoj level B1' - the words at it and one above come first."""
    return f"{len(picks)} {words_label(len(picks))}, tvoj level {levels()[language]}"


def render_html(language, picks, today):
    rows = []
    for pick in picks:
        lines = []
        for index, (text, sk) in enumerate(examples(pick)):
            shown = html.escape(text)
            if index == 0 and pick.get("context"):  # the highlighted sentence: the word in bold
                shown = marked(text, pick.get("word", ""), "<b>", "</b>", html.escape)
            lines.append(f"<i>{shown}</i>" + (f"<br>{html.escape(sk)}" if sk else ""))
        rows.append(
            "<tr>"
            f"<td><b>{html.escape(headword(pick))}</b><br><small>{html.escape(details(pick))}</small></td>"
            f"<td>{html.escape('; '.join(pick.get('meanings') or []))}</td>"
            f"<td>{'<br><br>'.join(lines)}</td>"
            "</tr>"
        )
    cell = "border:1px solid #ccc;padding:6px;vertical-align:top"
    table = "".join(rows).replace("<td>", f'<td style="{cell}">')
    return (
        '<div style="font-family:Segoe UI,Arial,sans-serif;font-size:14px">'
        f"<h2>{html.escape(subject(language, today))}</h2>"
        f"<p>{html.escape(intro(language, picks))}</p>"
        '<table style="border-collapse:collapse">'
        f'<tr><th style="{cell}">Slovo</th><th style="{cell}">Význam</th><th style="{cell}">Veta</th></tr>'
        f"{table}</table></div>"
    )


def words_label(count):
    return "slovo" if count == 1 else "slová" if 2 <= count <= 4 else "slov"


def markdown_words(picks):
    """The words of a Markdown digest, without its title - what a second
    run the same day appends to the file."""
    lines = []
    for pick in picks:
        lines.append(f"## {headword(pick)}")
        if details(pick):
            lines.append(f"_{details(pick)}_")
        lines.append("")
        lines.append("; ".join(pick.get("meanings") or []))
        for index, (text, sk) in enumerate(examples(pick)):
            if index == 0 and pick.get("context"):
                text = marked(text, pick.get("word", ""), "**", "**")
            lines.extend(["", f"> {text}"] + ([f"> {sk}"] if sk else []))
        lines.append("")
    return "\n".join(lines)


def render_markdown(language, picks, today):
    return "\n".join([f"# {subject(language, today)}", "", intro(language, picks), "", markdown_words(picks)])


def save_markdown(folder, language, picks, today):
    """Save the words as YYYY-MM-DD_words_from_pc.md in `folder`; when the
    file is already there (a second run that day), add them at its end -
    under the language's own title when the file doesn't have it yet
    (languages sharing a folder share the day's file)."""
    path = Path(folder) / FILE_NAME.format(today=today)
    if path.is_file():
        has_title = f"# {subject(language, today)}\n" in path.read_text(encoding="utf-8")
        text = markdown_words(picks) if has_title else render_markdown(language, picks, today)
        with path.open("a", encoding="utf-8", newline="\n") as file:
            file.write("\n" + text + "\n")
    else:
        path.write_text(render_markdown(language, picks, today) + "\n", encoding="utf-8", newline="\n")
    return path


def email_for(language):
    """Where the language's email goes: me.vocab-summary-email.<code> when
    set ("off" - or YAML's unquoted off, read as false - sends none), else
    me.vocab-summary-email. "" means no email."""
    value = (saved_config().get("me") or {}).get(f"vocab-summary-email.{language}")
    if value is False or (isinstance(value, str) and value.strip().lower() == OFF):
        return ""
    if isinstance(value, str) and value.strip():
        return value.strip()
    return (saved_value("me.vocab-summary-email") or "").strip()


def folder_for(language):
    """The language's vocab.<code>.folder, or "" for none."""
    if language in FOLDER_LANGUAGES:
        value = saved_value(f"vocab.{language}.folder")
    else:  # a language added in vocab.languages: its folder only in the YAML file
        node = (saved_config().get("vocab") or {}).get(language)
        value = node.get("folder") if isinstance(node, dict) else None
    return value.strip() if isinstance(value, str) else ""


def send_with_outlook(to, subject_text, body):
    """Send an HTML email through Outlook (classic) - the account already
    signed in, no password here. Outlook not running is started without a
    window; then the mail is pushed out before this returns."""
    import time

    import pythoncom
    import win32com.client

    pythoncom.CoInitialize()
    try:
        try:
            win32com.client.GetActiveObject("Outlook.Application")
            was_running = True
        except Exception:  # noqa: BLE001 - not running
            was_running = False
        outlook = win32com.client.Dispatch("Outlook.Application")
        mail = outlook.CreateItem(0)  # olMailItem
        mail.To = to
        mail.Subject = subject_text
        mail.HTMLBody = body
        mail.Send()
        if not was_running:
            # Started just for this: send now, before it may close again.
            outbox = outlook.Session.GetDefaultFolder(4)  # olFolderOutbox
            outlook.Session.SendAndReceive(False)
            for _ in range(60):
                if outbox.Items.Count == 0:
                    break
                time.sleep(1)
    finally:
        pythoncom.CoUninitialize()


def send_digest(today=None, send=send_with_outlook, log=print):
    """Send the waiting picks, one email per language. Returns the exit
    code: 0 when everything due went out (or nothing was due)."""
    today = today or datetime.now()
    waiting = unsent(read_picks())
    if not waiting:
        log("No new words - nothing to send.")
        return 0

    names = languages()
    if not any(email_for(language) or folder_for(language) for language in names):
        log("Not sent: set me.vocab-summary-email (or vocab.<code>.folder) in BoringStuff.yml or in Boring admin.")
        return 1

    failed = False
    for language in names:
        picks = [pick for pick in waiting if pick["language"] == language]
        if not picks:
            continue
        picks = ordered(picks, levels()[language])
        title = subject(language, today)
        email, folder = email_for(language), folder_for(language)
        if not email and not folder:  # a setting, not a failure: the words wait without holding up the day
            log(f"{title}: kept for later - no email and no vocab.{language}.folder for it.")
            continue
        try:
            if email:
                send(email, title, render_html(language, picks, today))
            if folder:
                saved = save_markdown(folder, language, picks, today)
        except Exception as error:  # noqa: BLE001 - the picks wait for the next run
            failed = True
            log(f"{title}: not sent - {error}")
            continue
        try:
            mark_sent([pick["id"] for pick in picks], today)
        except Exception as error:  # noqa: BLE001 - e.g. a sync client holding the file
            failed = True
            log(f"{title}: sent, but not marked sent - it may be sent again next time: {error}")
            continue
        where = [f"sent to {email}"] if email else []
        where += [f"saved to {saved.name}"] if folder else []
        log(f"{title}: {len(picks)} {words_label(len(picks))} " + " and ".join(where))
    return 1 if failed else 0


def status():
    waiting = unsent(read_picks())
    if waiting:
        names = languages()
        counts = ", ".join(
            f"{names[language]} {sum(pick['language'] == language for pick in waiting)}"
            for language in names
            if any(pick["language"] == language for pick in waiting)
        )
        print(f"Waiting to be sent: {counts}.")
    else:
        print("No new words waiting.")
    for language, name in languages().items():
        email, folder = email_for(language), folder_for(language)
        where = [f"email to {email}"] if email else []
        where += [f"file in {folder}"] if folder else []
        print(f"{name}: {', '.join(where) or 'nowhere (set me.vocab-summary-email or vocab.' + language + '.folder)'}")
    if sys.platform == "win32":
        from cases.vocab import schedule

        print(schedule.describe())


def last_run_path():
    return config_directory() / LAST_RUN_NAME


def last_run():
    """The day the scheduled run last finished, or None."""
    try:
        return date.fromisoformat(last_run_path().read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def due(now):
    """Whether the scheduled run should send now: not before
    vocab.digestTime, and only once a day."""
    try:
        start = time.fromisoformat(saved_value("vocab.digestTime"))
    except (TypeError, ValueError):
        start = time(0)
    return now.time() >= start and last_run() != now.date()


def scheduled_run(now=None, send=send_with_outlook, log=None):
    """What the task runs. Returns the exit code."""
    from cases.vocab import schedule

    now = now or datetime.now()
    log = log or log_to_file
    if not due(now):
        return 0  # too early, or today's run is done - logon and unlock runs end here
    record_usage("vocab-digest")
    schedule.sync_time(log=log)
    code = send_digest(now, send=send, log=log)
    if code == 0:
        path = last_run_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(now.date().isoformat() + "\n", encoding="utf-8")
    return code


def logged_scheduled_run(run=None, log=None):
    """scheduled_run(), with any error written to the log: the task runs
    under pythonw, where a traceback is lost (issue #150)."""
    run = run or scheduled_run
    log = log or log_to_file
    try:
        return run()
    except Exception:  # noqa: BLE001 - the log is the only place it can go
        log("Scheduled run stopped:\n" + traceback.format_exc().rstrip())
        return 1


def log_to_file(message):
    """The scheduled run has no console: its messages go to a log file."""
    path = config_directory() / LOG_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Email the vocabulary picked in translate, one email per language")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--now", action="store_true", help="send the waiting words now")
    group.add_argument("--run", action="store_true", help=argparse.SUPPRESS)  # what the morning task runs
    group.add_argument(
        "--fill-levels", action="store_true", help="ask Claude for the CEFR level of the words saved without one"
    )
    args = parser.parse_args(argv)

    if args.run:  # no console here - nothing may prompt or print
        if not is_allowed("vocab-digest"):
            sys.exit(1)
        sys.exit(logged_scheduled_run())

    ensure_allowed("vocab-digest")
    record_usage("vocab-digest")
    if args.now:
        sys.exit(send_digest())
    if args.fill_levels:
        from cases.vocab.levels import fill_levels

        sys.exit(fill_levels())
    status()


if __name__ == "__main__":
    main()
