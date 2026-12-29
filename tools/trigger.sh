#!/bin/zsh
# Dec 8, 2026 (Guy: "Fix it for good, it keeps happening"): the Mac's :04/:34 trigger for the Social Report.
# Starting a run while another is running or waiting made GitHub fail the extra run (red X, no jobs: runs 48192564889/48192582001).
# So: if a report run is already running or queued, wait for it (check every 30 s, up to 25 min), then start one. Never two at once.
GH=/opt/homebrew/bin/gh; R=pocketlabgames/social-report
# Guy, Dec 13: runs at :10 and :40 so the report is fresh at the full and half hour; "every hour ... around the 40 min mark but just for today":
# on Dec 13, 2026 the :10 slot is skipped (Google Analytics' daily limit ran out Dec 12), from Dec 14 both slots run.
if [[ "$(date +%F)" == "2026-12-13" && "$(date +%M)" -lt 30 ]]; then echo "$(date '+%F %T') Dec 13: :40 only; skipping this slot"; exit 0; fi
# Guy, Dec 13: hours listed in tools/skip-runs.txt are skipped ("skip the next two hourly runs")
if grep -qx "$(TZ=America/New_York date '+%F %H')" "$(dirname "$0")/skip-runs.txt" 2>/dev/null; then echo "$(date '+%F %T') hour listed in skip-runs.txt; skipping this slot"; exit 0; fi
# Guy, Dec 15 ("Do both, skip 12-4 and hourly game stats"): Google Analytics' daily limit ran out at 9:40 PM. No runs midnight-4 AM Eastern;
# the :40 run shows the :10 run's saved game stats (game=cache, no Google Analytics questions).
# Guy, Dec 19 2026 ("yes, remove the pause"): back to 24 hours; Dec 18 left 53,939 of 200,000 daily tokens at 11:10 PM ET (resets 3 AM ET)
# Guy, Dec 16: runs every 15 min (:10 :25 :40 :55); game stats still pulled at :10 only until the stream answers today (Dec 17 on)
GAME=pull; (( $(date +%-M) >= 20 )) && GAME=cache
# Guy, Dec 20 ("Fix it": page stuck 8:55-10:20 PM): the :10 game pull (16-23 min) made every refresh wait. Now the :10 slot starts the
# separate game.yml job (game stats only, own queue) and every page refresh shows the last saved game stats. Midnight hour keeps the old
# way: the saved stats are from the day before, so that one refresh pulls them itself.
# Dec 24 (Guy: "Social report isn't updating"): the midnight hour now uses game.yml too; the pull inside the page job ran past its 29-min limit.
if [[ "$GAME" == "pull" ]]; then
  gbusy=$($GH run list -R $R -w game.yml -L 3 --json status --jq '[.[] | select(.status != "completed")] | length' 2>/dev/null)
  if [[ "$gbusy" == "0" || -z "$gbusy" ]]; then echo "$(date '+%F %T') starting game stats"; $GH workflow run game.yml -R $R -f source=mac; else echo "$(date '+%F %T') game stats still running; not starting another"; fi
  GAME=cache
fi
# Dec 24, 2026 CHECK (Guy: "Social report isn't updating" ... "You will fix it and this will come up again"): the page sat at 11:55 PM for
# 3.75 hours and Guy found it. Every slot now reads the time of the newest published page ("Report ..." save on GitHub); older than
# STALE_MIN (50) minutes = a STALE line in this log and a banner on the Mac, whatever the cause.
last=$($GH api "repos/$R/commits?per_page=40" --jq '[.[] | select(.commit.message | startswith("Report "))][0].commit.committer.date' 2>/dev/null)
if [[ -n "$last" && "$last" != "null" ]]; then
  age=$(( ( $(date -u +%s) - $(date -u -j -f '%Y-%m-%dT%H:%M:%SZ' "$last" +%s) ) / 60 ))
  if (( age > ${STALE_MIN:-50} )); then
    echo "$(date '+%F %T') STALE: newest published page is $age min old"
    [[ -z "$STALE_TEST" ]] && /usr/bin/osascript -e "display notification \"No Social Report update for $age minutes\" with title \"Social Report is stuck\""
  fi
  [[ -n "$STALE_TEST" ]] && { echo "page age $age min (limit ${STALE_MIN:-50})"; exit 0; }
fi
for i in {1..50}; do
  busy=$($GH run list -R $R -w report.yml -L 5 --json status --jq '[.[] | select(.status != "completed")] | length' 2>/dev/null)
  [[ "$busy" == "0" ]] && break
  [[ -z "$busy" ]] && break   # GitHub not answering: just try to start, as before
  echo "$(date '+%F %T') a run is still going ($busy); waiting"
  sleep 30
done
busy=$($GH run list -R $R -w report.yml -L 5 --json status --jq '[.[] | select(.status != "completed")] | length' 2>/dev/null)
if [[ "$busy" != "0" && -n "$busy" ]]; then echo "$(date '+%F %T') still busy after 25 min; skipping this slot"; exit 0; fi
echo "$(date '+%F %T') $(/usr/bin/python3 "$(dirname "$0")/sim-builds.py" 2>&1 | tail -1)"   # Guy, Dec 29: new simulators on this Mac are left out of today's players from their first open
echo "$(date '+%F %T') starting"
$GH workflow run report.yml -R $R -f source=mac -f game=$GAME && sleep 5 && $GH run list -R $R -w report.yml -L 1 --json url --jq '.[0].url'
