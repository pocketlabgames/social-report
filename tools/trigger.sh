#!/bin/zsh
# Dec 8, 2026 (Guy: "Fix it for good, it keeps happening"): the Mac's :04/:34 trigger for the Social Report.
# Starting a run while another is running or waiting made GitHub fail the extra run (red X, no jobs: runs 48192564889/48192582001).
# So: if a report run is already running or queued, wait for it (check every 30 s, up to 25 min), then start one. Never two at once.
GH=/opt/homebrew/bin/gh; R=pocketlabgames/social-report
for i in {1..50}; do
  busy=$($GH run list -R $R -w report.yml -L 5 --json status --jq '[.[] | select(.status != "completed")] | length' 2>/dev/null)
  [[ "$busy" == "0" ]] && break
  [[ -z "$busy" ]] && break   # GitHub not answering: just try to start, as before
  echo "$(date '+%F %T') a run is still going ($busy); waiting"
  sleep 30
done
busy=$($GH run list -R $R -w report.yml -L 5 --json status --jq '[.[] | select(.status != "completed")] | length' 2>/dev/null)
if [[ "$busy" != "0" && -n "$busy" ]]; then echo "$(date '+%F %T') still busy after 25 min; skipping this slot"; exit 0; fi
echo "$(date '+%F %T') starting"
$GH workflow run report.yml -R $R && sleep 5 && $GH run list -R $R -w report.yml -L 1 --json url --jq '.[0].url'
