"""Guy, Dec 1: the site run (CHECK_LATER=1) saves the data check's inputs; this runs the same check after the page is live. Build log only."""
import os, pickle, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_report
T0 = time.time()
p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache", "check-args.pkl")
try:
    a = pickle.load(open(p, "rb"))
    chk = verify_report.run(*a["args"], today=a["today"])
    print(f"TIMING data check done: {time.time() - T0:.0f}s", flush=True)
    print(f"DATA CHECK: {chk.ok} matched, {len(chk.fails)} failed")
    from sources import ga4quota; print(ga4quota.line("data check"))
    for x in chk.fails:
        print("DATA CHECK FAILED:", x)
except Exception as e:
    print("DATA CHECK COULD NOT RUN:", type(e).__name__, e)
