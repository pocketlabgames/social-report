#!/usr/bin/env python3
"""Guy, Dec 29 2026 ("close that gap too"): iPhone simulators installed on this Mac must never count as players in the Social Report.
trigger.sh runs this before every page refresh: a simulator iOS build that isn't in Metrics/sim-builds.json on GitHub yet is added there, so
rc_lite.py leaves out its very first open. Builds are only ever added (a deleted simulator's old opens stay out). --dry prints, saves nothing."""
import base64, json, subprocess, sys

GH, R, P = "/opt/homebrew/bin/gh", "pocketlabgames/social-report", "Metrics/sim-builds.json"
run = lambda *a, **k: subprocess.run(a, capture_output=True, text=True, timeout=60, **k)

j = run("/usr/bin/xcrun", "simctl", "list", "runtimes", "-j")
if j.returncode:
    sys.exit("sim builds: simctl failed: " + j.stderr[:200])
mac = {r["buildversion"] for r in json.loads(j.stdout)["runtimes"] if r.get("platform", "iOS") == "iOS" and r.get("buildversion")}
mac |= {b[:-1] for b in mac if b.endswith("s")}   # a simulator can report its build without the trailing "s"
g = run(GH, "api", f"repos/{R}/contents/{P}?ref=main")
if g.returncode and "404" not in g.stderr + g.stdout:
    sys.exit("sim builds: GitHub not reached: " + g.stderr[:200])
f = json.loads(g.stdout) if not g.returncode else {}
have = set(json.loads(base64.b64decode(f["content"]))) if f else set()
new = sorted(mac - have)
if not new:
    print("sim builds: all", len(mac), "known"); sys.exit()
print("sim builds: adding", new)
if "--dry" in sys.argv:
    sys.exit()
body = {"message": "Simulator builds: " + ", ".join(new), "branch": "main", "content": base64.b64encode((json.dumps(sorted(have | mac), indent=1) + "\n").encode()).decode()}
if f:
    body["sha"] = f["sha"]
p = run(GH, "api", "-X", "PUT", f"repos/{R}/contents/{P}", "--input", "-", input=json.dumps(body))
if p.returncode:
    sys.exit("sim builds: save failed: " + (p.stderr or p.stdout)[:200])
print("sim builds: saved")
