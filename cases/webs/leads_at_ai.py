# Every Claude call of leadsAT (issue #165): `claude -p` without tools,
# with --output-format json so each call reports what it cost. The costs
# are added up per month in ~/.boring-stuff/leadsAT-ai-cost.json, and no
# call is made once leadsAT.aiMonthlyCapUsd is reached. On a subscription
# login the CLI's figure is an estimate, not a bill.

import json
import subprocess
from datetime import date

from cases.vocab import translator
from core.configuration.user_conf import config_directory, write_atomically

COST_NAME = "leadsAT-ai-cost.json"
TIMEOUT = 300  # seconds per call


class CapReached(translator.TranslationError):
    """This month's AI cost cap is reached - no more calls."""


def cost_path():
    return config_directory() / COST_NAME


def spent(month):
    """US dollars spent in `month` ("2026-12")."""
    try:
        data = json.loads(cost_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0.0
    try:
        return float(data.get(month, 0)) if isinstance(data, dict) else 0.0
    except (TypeError, ValueError):
        return 0.0


def add_cost(month, cost):
    try:
        data = json.loads(cost_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data[month] = round(spent(month) + cost, 6)
    path = cost_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomically(path, json.dumps(data, indent=1, sort_keys=True) + "\n")


def run_claude(prompt, model, folder):
    return subprocess.run(
        [
            translator.find_claude(),
            "-p",
            "--model",
            model,
            "--output-format",
            "json",
            "--tools",
            "",
            "--strict-mcp-config",
            "--no-session-persistence",
        ],
        input=prompt,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=folder,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),  # no console flash from the scheduled run
        timeout=TIMEOUT,
    )


def make_ask(cap, today=None, run=run_claude):
    """An ask(prompt, model) -> reply text that keeps to `cap` US dollars a
    month. Raises translator.TranslationError (CapReached at the cap)."""
    month = (today or date.today()).isoformat()[:7]

    def ask(prompt, model):
        if spent(month) >= cap:
            raise CapReached(f"this month's AI cost cap of {cap} USD is reached (leadsAT.aiMonthlyCapUsd)")
        folder = config_directory()  # no project settings from wherever this started
        folder.mkdir(parents=True, exist_ok=True)
        try:
            result = run(prompt, model, folder)
        except subprocess.TimeoutExpired:
            raise translator.TranslationError(f"Claude did not answer within {TIMEOUT} seconds") from None
        try:
            data = json.loads(result.stdout or "")
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        cost = data.get("total_cost_usd")
        if isinstance(cost, (int, float)) and cost > 0:
            add_cost(month, float(cost))
        reply = str(data.get("result") or "").strip()
        if result.returncode != 0 or data.get("is_error") or not reply:
            details = reply or (result.stderr or "").strip() or f"exit code {result.returncode}"
            raise translator.TranslationError(f"The Claude call failed: {details[:300]}")
        return reply

    return ask
