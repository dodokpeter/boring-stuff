# boring-setup leadsAT - the Windows scheduled task that runs leadsAT once
# a day at leadsAT.time (issue #163); boring-setup leadsSK the same for
# leadsSK at leadsSK.time (issue #168) and leadsESA at leadsESA.time
# (issue #170), each as its own task.
#
# boring-setup leadsAT              register (or refresh) the task
# boring-setup leadsAT --uninstall  remove it
#
# Built like the vocab-digest task (cases/vocab/schedule.py): daily at
# leadsAT.time, started when available after the PC was off, and again on
# logon and unlock - leadsAT itself makes sure only one run a day makes a
# draft, and none before leadsAT.time. It runs only while the user is
# logged on (no password is stored) and starts pythonw, so no console
# window flashes.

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

from cases.webs.leads_at import AT, SK
from cases.webs.leads_esa import ESA
from core.programs import system_program

TASK_NAME = "BoringStuffLeadsAT"
SCRIPT = Path(__file__).resolve().with_name("leads_at.py")
SCRIPTS = {"AT": SCRIPT, "SK": SCRIPT.with_name("leads_sk.py"), "ESA": SCRIPT.with_name("leads_esa.py")}
PYTHONW_PATH = Path(sys.executable).resolve().with_name("pythonw.exe")
COUNTRIES = {"leadsAT": AT, "leadsSK": SK, "leadsESA": ESA}


def task_name(country=AT):
    return f"BoringStuffLeads{country.code}"


def task_xml(time_of_day, today=None, country=AT):
    """The task definition: daily at `time_of_day` (HH:MM:SS), on logon and
    on unlock, running leadsAT --run with pythonw."""
    start = f"{(today or date.today()).isoformat()}T{time_of_day}"
    user = f"{os.environ.get('USERDOMAIN', '')}\\{getpass.getuser()}".lstrip("\\")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Boring Stuff: new {country.adjective} IT tenders as an Outlook draft ({country.command}).</Description>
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
      <Delay>PT2M</Delay>
    </LogonTrigger>
    <SessionStateChangeTrigger>
      <Enabled>true</Enabled>
      <StateChange>SessionUnlock</StateChange>
      <UserId>{escape(user)}</UserId>
      <Delay>PT2M</Delay>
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
      <Arguments>"{escape(str(SCRIPTS[country.code]))}" --run</Arguments>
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


def register(time_of_day, country=AT):
    """Create the task, or replace it (/F) - also how a new time is applied."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "task.xml"
        path.write_text(task_xml(time_of_day, country=country), encoding="utf-16")
        result = schtasks("/Create", "/TN", task_name(country), "/XML", str(path), "/F")
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "schtasks failed").strip())


def registered_time(country=AT):
    """The task's daily time (HH:MM:SS), or None if there is no task."""
    result = schtasks("/Query", "/TN", task_name(country), "/XML")
    if result.returncode != 0:
        return None
    match = re.search(r"<StartBoundary>[^<]*T(\d\d:\d\d:\d\d)", result.stdout)
    return match.group(1) if match else ""


def describe(country=AT):
    current = registered_time(country)
    if current is None:
        return f"Daily task: not set up (boring-setup {country.command})."
    return f"Daily task: at {current[:5]}, or at the next logon or unlock after it."


def install(country=AT):
    time_of_day = country.setting("time")
    register(time_of_day, country)
    name = task_name(country)
    print(f"Registered '{name}': {country.command} makes the Outlook draft daily at {time_of_day[:5]}.")
    print("A run missed while the PC is off or asleep happens when you log on or unlock it - once a day.")
    print(f"Outlook (classic) must be set up on this PC; the log is ~/.boring-stuff/{country.command}.log.")


def uninstall(country=AT):
    name = task_name(country)
    if registered_time(country) is None:
        print(f"'{name}' is not registered - nothing to remove.")
        return
    result = schtasks("/Delete", "/TN", name, "/F")
    if result.returncode != 0:
        print(f"Couldn't remove '{name}': {(result.stderr or result.stdout or 'schtasks failed').strip()}")
        sys.exit(1)
    print(f"Removed '{name}'.")


def main(argv=None, country=AT):
    parser = argparse.ArgumentParser(description=f"Set up the daily {country.command} task")
    parser.add_argument("--uninstall", action="store_true", help="remove the task")
    args = parser.parse_args(argv)
    if args.uninstall:
        uninstall(country)
        return
    try:
        install(country)
    except RuntimeError as error:
        print(f"Couldn't register the task: {error}")
        sys.exit(1)
