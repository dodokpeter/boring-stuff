#! python3
# The taskbar Jump List's last 3 items: last week's 3 most-used commands
# (issue #53). Every Monday a scheduled task (registered by boring-setup
# taskbar) looks at the past calendar week in usage.jsonl and, if it was a
# busy one - more than 3 distinct commands and more than 50 runs - puts its
# top 3 at the bottom of the Jump List. A quieter week leaves the list as
# it is.
#
# Any command can get a slot, even one that needs arguments (it then shows
# its usage message); a command that isn't installed any more is skipped and
# the next one moves up. The chosen 3 are kept in ~/.boring-stuff/
# jumplist-top.json, so re-running boring-setup taskbar keeps them.
#
# Like the vocab-digest task, a Monday the PC is off is caught up as soon as
# it is on again ("start when available"); it runs only while the user is
# logged on and starts pythonw, so no console window flashes.

import argparse
import getpass
import json
import os
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from core.configuration.user_conf import config_directory, write_atomically
from core.programs import system_program
from core.stats import read_usage_entries, top_commands, week_start

TOP_COUNT = 3
MORE_THAN_DISTINCT = 3
MORE_THAN_RUNS = 50
STATE_NAME = "jumplist-top.json"
LOG_NAME = "jumplist-refresh.log"
TASK_NAME = "BoringStuffJumpListRefresh"
RUN_AT = "06:00:00"  # Monday morning; a missed run happens when the PC is on again
THIS_SCRIPT = Path(__file__).resolve()
PYTHONW_PATH = Path(sys.executable).resolve().with_name("pythonw.exe")


def last_week(today):
    """(Monday, Sunday) of the calendar week before `today`'s."""
    monday = week_start(today) - timedelta(weeks=1)
    return monday, monday + timedelta(days=6)


def weekly_top(entries, today, installed):
    """Last week's top commands for the Jump List, or None if the week was
    too quiet to change it. `installed(command)` says whether a command can
    still be started."""
    monday, sunday = last_week(today)
    week = [entry for entry in entries if monday <= entry[1].date() <= sunday]
    ranked = top_commands(week)
    if len(ranked) <= MORE_THAN_DISTINCT or len(week) <= MORE_THAN_RUNS:
        return None
    return [command for command, _count in ranked if installed(command)][:TOP_COUNT]


def state_path():
    return config_directory() / STATE_NAME


def saved_top():
    """The commands in the Jump List's last slots now - [] if none."""
    try:
        data = json.loads(state_path().read_text(encoding="utf-8"))
        commands = data.get("commands", [])
        return [command for command in commands if isinstance(command, str)][:TOP_COUNT]
    except Exception:  # noqa: BLE001 - missing or damaged: no top commands
        return []


def save_top(week, commands):
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"week": week.isoformat(), "commands": commands}
    write_atomically(path, json.dumps(data, indent=2) + "\n")


def refresh(today=None, entries=None, rebuild=None, log=print):
    """Put last week's top commands into the Jump List, if the week was
    busy enough. Returns the commands, or None when the list was left as
    it is."""
    from cases.devs.taskbar import setup_taskbar_icon
    from core.wrappers import command_path

    today = today or date.today()
    entries = read_usage_entries() if entries is None else entries
    top = weekly_top(entries, today, lambda command: command_path(command).is_file())
    monday, sunday = last_week(today)
    if top is None:
        log(f"Week {monday} - {sunday}: not busy enough, the Jump List stays as it is.")
        return None
    save_top(monday, top)
    (rebuild or setup_taskbar_icon.register_jump_list)()
    log(f"Week {monday} - {sunday}: the Jump List now ends with {', '.join(top)}.")
    return top


# --- the scheduled task -------------------------------------------------------


def task_xml(today=None):
    start = f"{(today or date.today()).isoformat()}T{RUN_AT}"
    user = f"{os.environ.get('USERDOMAIN', '')}\\{getpass.getuser()}".lstrip("\\")
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Boring Stuff: puts last week's most-used commands at the bottom of the taskbar Jump List.</Description>
  </RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <StartBoundary>{start}</StartBoundary>
      <Enabled>true</Enabled>
      <ScheduleByWeek>
        <DaysOfWeek><Monday /></DaysOfWeek>
        <WeeksInterval>1</WeeksInterval>
      </ScheduleByWeek>
    </CalendarTrigger>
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
    <ExecutionTimeLimit>PT10M</ExecutionTimeLimit>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(str(PYTHONW_PATH))}</Command>
      <Arguments>"{escape(str(THIS_SCRIPT))}" --run</Arguments>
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


def install_task():
    """Register the weekly task, or replace it (/F) - a re-run of the setup
    points it at the current install."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "task.xml"
        path.write_text(task_xml(), encoding="utf-16")
        result = schtasks("/Create", "/TN", TASK_NAME, "/XML", str(path), "/F")
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "schtasks failed").strip())


def task_registered():
    return schtasks("/Query", "/TN", TASK_NAME).returncode == 0


def remove_task():
    """Remove the weekly task. Returns whether there was one."""
    if not task_registered():
        return False
    schtasks("/Delete", "/TN", TASK_NAME, "/F")
    return True


def remove_state():
    state_path().unlink(missing_ok=True)


def log_to_file(message):
    """The scheduled run has no console: its messages go to a log file."""
    path = config_directory() / LOG_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Put last week's most-used commands at the bottom of the Jump List")
    parser.add_argument("--run", action="store_true", help="what the Monday task runs")
    args = parser.parse_args(argv)
    if args.run:
        try:
            refresh(log=log_to_file)
        except Exception as error:  # noqa: BLE001 - no console: log it
            log_to_file(f"Refresh failed: {error}")
            sys.exit(1)
        return
    top = saved_top()
    print(f"At the bottom of the Jump List: {', '.join(top) if top else 'nothing yet'}.")
    print(f"The weekly task is {'set up' if task_registered() else 'not set up (boring-setup taskbar)'}.")


if __name__ == "__main__":
    main()
