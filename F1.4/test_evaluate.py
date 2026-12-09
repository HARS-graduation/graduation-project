"""Checks evaluate_fight.py against numbers worked out by hand (see comments)."""
import os, subprocess, sys, tempfile, json
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, here)
import evaluate_fight as ef

close = lambda a, b: abs(a - b) < 1e-9
P = lambda n: os.path.join(here, n)

# ------------------------------------------------------------------ EVENT mode
labels = ef.load_event_labels(P("demo_event_labels.csv"))   # non_fight / uncertain are aliased
preds = ef.load_event_preds(P("demo_event_preds.csv"))

# tolerance 0, threshold 0.5: kept 5 preds. TP: (21,29),(24,28). FA: (40,45) and (13.8,15)
# (touches fight 10-14 for only 0.2s < 0.5). Ignored: (62,66) inside the uncertain part.
# 2 fights, 1 detected. Delay = 21-20 = 1.0. Non-fight seconds = 20+30+30+10+36 = 126.
s, missed, fas = ef.evaluate_events(labels, preds, 0.5, 0.5, 0.0)
assert (s["true_positive_predictions"], s["false_alarms"], s["ignored_in_uncertain"]) == (2, 2, 1), s
assert (s["fights_total"], s["fights_detected"], s["fights_missed"]) == (2, 1, 1), s
assert close(s["precision"], 0.5) and close(s["recall"], 0.5) and close(s["f1"], 0.5), s
assert close(s["delay_mean_sec"], 1.0), s
assert close(s["no_fight_hours"], 126 / 3600) and close(s["false_alarms_per_hour"], 2 / (126 / 3600)), s
assert missed == [("b.mp4", 10.0, 14.0)], missed

# tolerance 2 (F1.1 default): fight b widened to 8-16, so (13.8,15) now matches (1.2s overlap).
# TP preds 3, FA 1 (40,45), precision 3/4, recall 2/2, F1 = 2*.75*1/1.75 = 6/7.
# delays: fight a 21-20 = 1.0, fight b 13.8-10 = 3.8 -> mean 2.4, median 2.4
s, missed, _ = ef.evaluate_events(labels, preds, 0.5, 0.5, 2.0)
assert (s["true_positive_predictions"], s["false_alarms"]) == (3, 1), s
assert close(s["precision"], 0.75) and close(s["recall"], 1.0) and close(s["f1"], 6 / 7), s
assert close(s["delay_mean_sec"], 2.4) and missed == [], s

# threshold 0.3 (tol 0): extra low-score pred (5,8) is a false alarm -> FA 3, precision 2/5
s, _, _ = ef.evaluate_events(labels, preds, 0.3, 0.5, 0.0)
assert s["false_alarms"] == 3 and close(s["precision"], 0.4), s

# threshold 0.9: only the two preds on the real fight -> precision 1, recall 0.5, F1 2/3
s, _, _ = ef.evaluate_events(labels, preds, 0.9, 0.5, 0.0)
assert s["false_alarms"] == 0 and close(s["precision"], 1.0) and close(s["recall"], 0.5) and close(s["f1"], 2 / 3), s

# no predictions: nothing detected, F1 is 0
s, _, _ = ef.evaluate_events(labels, [], 0.5, 0.5, 0.0)
assert s["fights_detected"] == 0 and s["recall"] == 0 and s["f1"] == 0, s

# ------------------------------------------------------------------- CLIP mode
cl, excluded = ef.load_clip_labels(P("demo_clip_labels.csv"))
sc = ef.load_clip_preds(P("demo_clip_preds.csv"))
assert excluded == 1 and len(cl) == 6          # c7 uncertain is dropped
# threshold 0.5: fights c1 .9 c2 .6 c3 .3 -> TP 2, FN 1. Non-fights c4 .8 (hug) c5 .2 c6 .1 -> FP 1, TN 2.
# precision 2/3, recall 2/3, F1 2/3, accuracy 4/6, FPR 1/3.
m = ef.evaluate_clips(cl, sc, 0.5)
assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (2, 1, 1, 2), m
assert close(m["precision"], 2 / 3) and close(m["recall"], 2 / 3) and close(m["f1"], 2 / 3), m
assert close(m["accuracy"], 4 / 6) and close(m["false_positive_rate"], 1 / 3), m
assert m["fp_rate_by_subtype"]["hug"]["rate"] == 1.0 and m["fp_rate_by_subtype"]["normal"]["rate"] == 0.0, m
# ROC-AUC: 9 pairs, fight scores {.9,.6,.3} vs non-fight {.8,.2,.1}: 3 + 2 + 2 = 7 wins -> 7/9
pos = [sc[c] for c, (f, _) in cl.items() if f]; neg = [sc[c] for c, (f, _) in cl.items() if not f]
assert close(ef.roc_auc(pos, neg), 7 / 9)
assert close(ef.roc_auc([0.5], [0.5]), 0.5)    # a tie counts half

# ------------------------------------------------------------ command line, both modes
def run(*a):
    return subprocess.run([sys.executable, "-I", P("evaluate_fight.py"), *a], capture_output=True, text=True)

out = tempfile.mkdtemp()
r = run("--mode", "event", P("demo_event_labels.csv"), P("demo_event_preds.csv"), "--out", out)
assert r.returncode == 0, r.stderr
assert sorted(os.listdir(out)) == ["errors.csv", "summary.json", "sweep.csv"]
out2 = tempfile.mkdtemp()
r = run("--mode", "clip", P("demo_clip_labels.csv"), P("demo_clip_preds.csv"), "--out", out2)
assert r.returncode == 0, r.stderr
assert abs(json.load(open(os.path.join(out2, "summary.json")))["roc_auc"] - 7 / 9) < 1e-9
# a labelled clip without a prediction must stop the run
bad = os.path.join(tempfile.mkdtemp(), "p.csv")
open(bad, "w").write("clip_id,score\nc1,0.9\n")
r = run("--mode", "clip", P("demo_clip_labels.csv"), bad, "--out", tempfile.mkdtemp())
assert r.returncode != 0 and "no prediction" in (r.stdout + r.stderr)
print("ALL TESTS PASSED")
