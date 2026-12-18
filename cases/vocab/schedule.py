# boring-setup vocab - the Windows scheduled task that runs vocab-digest each
# morning at vocab.digestTime (issue #125).
#
# boring-setup vocab              register (or refresh) the task
# boring-setup vocab --uninstall  remove it
#
# Unlike batch-schedule, a run missed while the PC was off or asleep still
# happens that day: "start when available" catches up after the PC is on,
# and the task also starts when you log on or unlock the PC. A laptop in
# modern standby may wake for a moment, start the task and fall asleep
# again, suspending it - Windows then stops it and doesn't try again that
# day; the next unlock does. vocab-digest itself makes sure only one run a
# day sends, and none before vocab.digestTime (digest.py). That needs the
# task's XML; schtasks' own options can't set it. It runs only while the
# user is logged on (no password is stored) and starts pythonw, so no
# console window flashes.

import argparse
import getpass
import os
import re
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from cases.vocab.vocabulary import saved_value
from core.programs import system_program

TASK_NAME = "BoringStuffVocabDigest"
DIGEST_SCRIPT = Path(__file__).resolve().with_name("digest.py")
PYTHONW_PATH = Path(sys.executable).resolve().with_name("pythonw.exe")


def task_xml(time_of_day, today=None):
    """The task definition: daily at `time_of_day` (HH:MM:SS), started when
    available, running vocab-digest --run with pythonw."""
    start = f"{(today or date.today()).isoformat()}T{time_of_day}"
    user = f"{os.environ.get('USERDOMAIN', '')}\\{getpass.getuser()}".lstrip("\\")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Boring Stuff: emails the vocabulary picked in translate (vocab-digest).</Description>
  </RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>{start}</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay>
    </CalendarTrigger>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{escape(user)}</UserId>
      <Delay>PT1M</Delay>
    </LogonTrigger>
    <SessionStateChangeTrigger>
      <Enabled>true</Enabled>
      <StateChange>SessionUnlock</StateChange>
      <UserId>{escape(user)}</UserId>
      <Delay>PT1M</Delay>
    </SessionStateChangeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{escape(user)}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <StartWhenAvailable>true</StartWhenAvailable>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <ExecutionTimeLimit>PT30M</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(PYTHONW_PATH))}</Command>
      <Arguments>"{escape(str(DIGEST_SCRIPT))}" --run</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def schtasks(*args):
    return subprocess.run(
        [system_program("schtasks"), *args],
        capture_output=True,
        text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def register(time_of_day):
    """Create the task, or replace it (/F) - also how a new time is applied."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "task.xml"
        path.write_text(task_xml(time_of_day), encoding="utf-16")
        result = schtasks("/Create", "/TN", TASK_NAME, "/XML", str(path), "/F")
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "schtasks failed").strip())


def registered_time():
    """The task's daily time (HH:MM:SS), or None if there is no task."""
    xml = registered_xml()
    if xml is None:
        return None
    match = re.search(r"<StartBoundary>[^<]*T(\d\d:\d\d:\d\d)", xml)
    return match.group(1) if match else ""


def registered_xml():
    """The registered task's XML, or None if there is no task."""
    result = schtasks("/Query", "/TN", TASK_NAME, "/XML")
    return result.stdout if result.returncode == 0 else None


def sync_time(log=print):
    """Called by the morning run: a vocab.digestTime changed since setup is
    applied to the task, and a task set up before the logon and unlock
    triggers existed gets them."""
    wanted = saved_value("vocab.digestTime")
    xml = registered_xml()
    if xml is None:
        return
    current = registered_time()
    outdated = "SessionUnlock" not in xml
    if current != wanted or outdated:
        try:
            register(wanted)
            log(f"Updated the morning task ({wanted}, also on logon and unlock).")
        except RuntimeError as error:
            log(f"Couldn't update the morning task: {error}")


def describe():
    current = registered_time()
    if current is None:
        return "Morning task: not set up (boring-setup vocab)."
    return f"Morning task: daily at {current[:5]}."


def install():
    time_of_day = saved_value("vocab.digestTime")
    register(time_of_day)
    print(f"Registered '{TASK_NAME}': vocab-digest emails the picked words daily at {time_of_day[:5]}.")
    print("A run missed while the PC is off or asleep happens when you log on or unlock it - once a day.")
    if not (saved_value("me.vocab-summary-email") or "").strip():
        print("Set me.vocab-summary-email (BoringStuff.yml or Boring admin) - without it no email is sent,")
        print("only the files of languages with a vocab.<code>.folder are saved.")


def uninstall():
    if registered_time() is None:
        print(f"'{TASK_NAME}' is not registered - nothing to remove.")
        return
    schtasks("/Delete", "/TN", TASK_NAME, "/F")
    print(f"Removed '{TASK_NAME}'.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Set up the morning vocabulary email task")
    parser.add_argument("--uninstall", action="store_true", help="remove the task")
    args = parser.parse_args(argv)
    if args.uninstall:
        uninstall()
        return
    try:
        install()
    except RuntimeError as error:
        print(f"Couldn't register the task: {error}")
        sys.exit(1)
