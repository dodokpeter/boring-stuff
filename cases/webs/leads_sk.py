#! python3
# leadsSK - new public IT tenders in Slovakia (focus: Bratislava) from TED,
# as their own Outlook draft "Summary leads for SK YYYY-MM-DD" with a CSV
# attached (issue #168). The same code as leadsAT (leads_at.py, Country SK):
#
# leadsSK                 search, then create the draft in Outlook (Drafts)
# leadsSK --lookback 30   search the last 30 days instead of leadsSK.lookbackDays
# leadsSK --dry-run       search and print the digest - no draft, nothing remembered
# leadsSK --no-summary    no Claude calls (TED's own description, no go/no-go)
# leadsSK --status        the settings and the daily task
#
# Settings are leadsSK.* (query, cpv, keywords, recipients, lookbackDays,
# emptyDraft, time); the Claude model, go/no-go score, skills matrix and the
# monthly AI cost cap are leadsAT's - the cap counts both commands' calls.
# State: ~/.boring-stuff/leadsSK-seen.json, log leadsSK.log, daily task
# boring-setup leadsSK.

from cases.webs import leads_at
from core.policy import ensure_allowed


def main(argv=None):
    leads_at.command(argv, leads_at.SK, check=lambda: ensure_allowed("leadsSK"))


if __name__ == "__main__":
    main()
