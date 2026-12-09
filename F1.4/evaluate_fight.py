#!/usr/bin/env python3
"""
evaluate_fight.py  --  Task F1.4: fight-detection evaluation

Two modes (follows the approved Task F1.1 definition by Ahmed):

CLIP mode  (RWF-2000 clips, one score per 5 s clip)
    python evaluate_fight.py --mode clip clips_split_val.csv clip_preds.csv --out results/
    labels : the clips CSV from F1.3   (needs columns: clip_id, label; optional: negative_subtype)
    preds  : clip_id,score             (score 0..1, higher = more likely a fight)

EVENT mode (long videos with fight intervals: CCTV-Fights, UCF-Crime)
    python evaluate_fight.py --mode event labels.csv preds.csv --out results/
    labels : video,start_sec,end_sec,label   (label = fight | non_fight | uncertain)
    preds  : video,start_sec,end_sec,score

Labels `non_fight` / `no_fight` and `uncertain` / `unclear` are accepted as the same thing.
`uncertain` clips and segments are excluded from every metric.

Event matching (F1.1 section 7):
  * A prediction is a TRUE POSITIVE if it overlaps a real fight interval that was widened
    by +-tolerance seconds (default 2) by at least min(min_overlap, lengths) seconds.
  * A fight is DETECTED if at least one prediction matches it; otherwise it is MISSED.
  * A prediction that matches no fight is a FALSE ALARM, unless it overlaps an `uncertain`
    segment -- then it is ignored.
  * Detection delay = start of the earliest matching prediction - real fight start (>= 0),
    for detected fights only.

Only the Python standard library is used.
"""
import argparse
import csv
import json
import os
import statistics
import sys

ALIASES = {"fight": "fight", "non_fight": "no_fight", "nonfight": "no_fight", "no_fight": "no_fight",
           "uncertain": "unclear", "unclear": "unclear"}

# Targets proposed in F1.1 section 6 (placeholders to confirm with the supervisor)
TARGETS = {"false_alarms_per_hour": 1.0, "recall": 0.80, "delay_sec": 5.0}


# ----------------------------------------------------------------------------- io
def read_csv(path, need_any):
    """need_any: list of tuples; for each tuple at least one name must exist. Returns rows, resolved names."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames or []
        names = []
        for group in need_any:
            hit = next((c for c in group if c in cols), None)
            if hit is None:
                sys.exit(f"{path}: need one of the columns {list(group)}; found {cols}")
            names.append(hit)
        return list(reader), names


def norm_label(raw, where):
    lab = ALIASES.get(str(raw).strip().lower())
    if lab is None:
        sys.exit(f"{where}: unknown label '{raw}' (use fight / non_fight / uncertain)")
    return lab


def num(raw, where):
    try:
        return float(raw)
    except (TypeError, ValueError):
        sys.exit(f"{where}: '{raw}' is not a number")


# --------------------------------------------------------------------- event mode
def load_event_labels(path):
    rows, (cv, cs, ce, cl) = read_csv(path, [("video", "source_video"), ("start_sec", "start_s"),
                                             ("end_sec", "end_s"), ("label",)])
    by_video = {}
    for i, r in enumerate(rows, start=2):
        s, e = num(r[cs], f"{path} line {i}"), num(r[ce], f"{path} line {i}")
        if e <= s:
            sys.exit(f"{path} line {i}: end must be greater than start")
        by_video.setdefault(r[cv].strip(), []).append((s, e, norm_label(r[cl], f"{path} line {i}")))
    return by_video


def load_event_preds(path):
    rows, (cv, cs, ce, csc) = read_csv(path, [("video", "source_video"), ("start_sec", "start_s"),
                                              ("end_sec", "end_s"), ("score",)])
    out = []
    for i, r in enumerate(rows, start=2):
        s, e, sc = (num(r[cs], f"{path} line {i}"), num(r[ce], f"{path} line {i}"),
                    num(r[csc], f"{path} line {i}"))
        if e <= s:
            sys.exit(f"{path} line {i}: end must be greater than start")
        out.append((r[cv].strip(), s, e, sc))
    return out


def overlap(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def need(min_overlap, *lengths):
    return min(min_overlap, *lengths)


def evaluate_events(labels, preds, threshold, min_overlap, tolerance=0.0):
    kept = [p for p in preds if p[3] >= threshold]
    fights = [(v, s, e) for v, segs in labels.items() for s, e, lab in segs if lab == "fight"]
    no_fight_seconds = sum(e - s for segs in labels.values() for s, e, lab in segs if lab == "no_fight")
    by_video = {}
    for i, (v, _, _) in enumerate(fights):
        by_video.setdefault(v, []).append(i)

    tp_preds, false_alarms, ignored, matched = [], [], [], {}
    for v, ps, pe, sc in kept:
        hit = False
        for i in by_video.get(v, []):
            _, fs, fe = fights[i]
            ws, we = fs - tolerance, fe + tolerance
            if overlap(ps, pe, ws, we) >= need(min_overlap, pe - ps, we - ws):
                matched.setdefault(i, []).append(ps)
                hit = True
        if hit:
            tp_preds.append((v, ps, pe, sc))
        elif any(lab == "unclear" and overlap(ps, pe, s, e) >= need(min_overlap, pe - ps, e - s)
                 for s, e, lab in labels.get(v, [])):
            ignored.append((v, ps, pe, sc))
        else:
            false_alarms.append((v, ps, pe, sc))

    delays = [max(0.0, min(st) - fights[i][1]) for i, st in matched.items()]
    missed = [fights[i] for i in range(len(fights)) if i not in matched]
    n_f, n_d, tp, fa = len(fights), len(matched), len(tp_preds), len(false_alarms)
    precision = tp / (tp + fa) if (tp + fa) else None
    recall = n_d / n_f if n_f else None
    if recall is None:
        f1 = None
    elif precision and recall:
        f1 = 2 * precision * recall / (precision + recall)
    else:
        f1 = 0.0
    hours = no_fight_seconds / 3600.0
    return {
        "threshold": threshold, "fights_total": n_f, "fights_detected": n_d, "fights_missed": len(missed),
        "predictions_kept": len(kept), "true_positive_predictions": tp, "false_alarms": fa,
        "ignored_in_uncertain": len(ignored), "precision": precision, "recall": recall, "f1": f1,
        "no_fight_hours": hours, "false_alarms_per_hour": (fa / hours) if hours > 0 else None,
        "delay_mean_sec": statistics.mean(delays) if delays else None,
        "delay_median_sec": statistics.median(delays) if delays else None,
    }, missed, false_alarms


# ---------------------------------------------------------------------- clip mode
def load_clip_labels(path):
    rows, (cid, cl) = read_csv(path, [("clip_id",), ("label",)])
    out, excluded = {}, 0
    has_sub = rows and "negative_subtype" in rows[0]
    for i, r in enumerate(rows, start=2):
        lab = norm_label(r[cl], f"{path} line {i}")
        if lab == "unclear":
            excluded += 1
            continue
        key = r[cid].strip()
        if key in out:
            sys.exit(f"{path} line {i}: duplicate clip_id '{key}'")
        sub = (r.get("negative_subtype") or "").strip() if has_sub else ""
        out[key] = (lab == "fight", sub)
    return out, excluded


def load_clip_preds(path):
    rows, (cid, csc) = read_csv(path, [("clip_id",), ("score",)])
    out = {}
    for i, r in enumerate(rows, start=2):
        out[r[cid].strip()] = num(r[csc], f"{path} line {i}")
    return out


def roc_auc(pos, neg):
    """Probability a random fight clip scores above a random non-fight clip (ties count 0.5)."""
    if not pos or not neg:
        return None
    total = 0.0
    for p in pos:
        for n in neg:
            total += 1.0 if p > n else (0.5 if p == n else 0.0)
    return total / (len(pos) * len(neg))


def evaluate_clips(labels, scores, threshold):
    tp = fp = fn = tn = 0
    sub_fp, sub_n = {}, {}
    for cid, (is_fight, sub) in labels.items():
        pred = scores[cid] >= threshold
        if is_fight:
            tp, fn = (tp + 1, fn) if pred else (tp, fn + 1)
        else:
            fp, tn = (fp + 1, tn) if pred else (fp, tn + 1)
            if sub:
                sub_n[sub] = sub_n.get(sub, 0) + 1
                sub_fp[sub] = sub_fp.get(sub, 0) + (1 if pred else 0)
    n = tp + fp + fn + tn
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    if recall is None:
        f1 = None
    elif precision and recall:
        f1 = 2 * precision * recall / (precision + recall)
    else:
        f1 = 0.0
    return {
        "threshold": threshold, "clips": n, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": precision, "recall": recall, "f1": f1,
        "accuracy": (tp + tn) / n if n else None,
        "false_positive_rate": fp / (fp + tn) if (fp + tn) else None,
        "fp_rate_by_subtype": {k: {"clips": sub_n[k], "false_positives": sub_fp[k],
                                   "rate": sub_fp[k] / sub_n[k]} for k in sorted(sub_n)},
    }


# -------------------------------------------------------------------------- main
def fmt(x, nd=3):
    return "-" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def write_sweep(path, rows):
    cols = [c for c in rows[0].keys() if not isinstance(rows[0][c], dict)]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def run_event(args):
    labels = load_event_labels(args.labels)
    preds = load_event_preds(args.preds)
    unknown = sorted({p[0] for p in preds} - set(labels))
    if unknown:
        print(f"WARNING: predictions for videos not in labels are ignored: {unknown}", file=sys.stderr)
        preds = [p for p in preds if p[0] in labels]
    args_ = (args.min_overlap, args.tolerance)
    m, missed, fas = evaluate_events(labels, preds, args.threshold, *args_)
    sweep = [evaluate_events(labels, preds, k / 10, *args_)[0] for k in range(1, 10)]

    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump({"mode": "event", "main": m, "min_overlap_sec": args.min_overlap,
                   "tolerance_sec": args.tolerance}, f, indent=2)
    write_sweep(os.path.join(args.out, "sweep.csv"), sweep)
    with open(os.path.join(args.out, "errors.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["type", "video", "start_sec", "end_sec", "score"])
        for v, s, e in missed:
            w.writerow(["missed_fight", v, s, e, ""])
        for v, s, e, sc in fas:
            w.writerow(["false_alarm", v, s, e, sc])

    print(f"\n=== EVENT mode, threshold {args.threshold}, tolerance +-{args.tolerance}s, "
          f"min overlap {args.min_overlap}s ===")
    print(f"Fights: {m['fights_detected']}/{m['fights_total']} detected, {m['fights_missed']} missed")
    print(f"Predictions kept: {m['predictions_kept']}  (true {m['true_positive_predictions']}, "
          f"false alarms {m['false_alarms']}, ignored in uncertain {m['ignored_in_uncertain']})")
    print(f"Precision {fmt(m['precision'])}   Recall {fmt(m['recall'])}   F1 {fmt(m['f1'])}")
    print(f"False alarms per hour of non-fight video: {fmt(m['false_alarms_per_hour'], 1)}  "
          f"(over {fmt(m['no_fight_hours'], 3)} h)")
    print(f"Detection delay: mean {fmt(m['delay_mean_sec'], 2)}s, median {fmt(m['delay_median_sec'], 2)}s")
    print("\nTargets from F1.1 section 6 (placeholders):")
    checks = [
        ("False alarms per hour <= %.0f" % TARGETS["false_alarms_per_hour"], m["false_alarms_per_hour"],
         lambda v: v <= TARGETS["false_alarms_per_hour"]),
        ("Recall >= %.0f%%" % (TARGETS["recall"] * 100), m["recall"], lambda v: v >= TARGETS["recall"]),
        ("Median delay <= %.0f s" % TARGETS["delay_sec"], m["delay_median_sec"],
         lambda v: v <= TARGETS["delay_sec"]),
    ]
    for name, val, ok in checks:
        print(f"  {name:32s} -> {'n/a' if val is None else ('PASS' if ok(val) else 'FAIL')} ({fmt(val, 2)})")
    print("\nThreshold sweep:")
    print("thr   prec   recall  f1     FA   FA/h    delay")
    for s in sweep:
        print(f"{s['threshold']:.1f}   {fmt(s['precision']):>5}  {fmt(s['recall']):>6}  {fmt(s['f1']):>5}  "
              f"{s['false_alarms']:>3}  {fmt(s['false_alarms_per_hour'], 1):>6}  {fmt(s['delay_mean_sec'], 2):>5}")


def run_clip(args):
    labels, excluded = load_clip_labels(args.labels)
    scores = load_clip_preds(args.preds)
    missing = sorted(set(labels) - set(scores))
    if missing:
        msg = f"{len(missing)} labelled clips have no prediction (first: {missing[:3]})"
        if not args.allow_missing:
            sys.exit(f"ERROR: {msg}. Use --allow-missing to drop them (this changes the result).")
        print(f"WARNING: {msg}; they are dropped.", file=sys.stderr)
        labels = {k: v for k, v in labels.items() if k in scores}
    extra = len(set(scores) - set(labels))
    if extra:
        print(f"NOTE: {extra} predictions have no label (or are uncertain) and are ignored.", file=sys.stderr)

    m = evaluate_clips(labels, scores, args.threshold)
    sweep = [evaluate_clips(labels, scores, k / 20) for k in range(1, 20)]
    pos = [scores[c] for c, (f, _) in labels.items() if f]
    neg = [scores[c] for c, (f, _) in labels.items() if not f]
    auc = roc_auc(pos, neg)
    # lowest FPR that still reaches the recall target
    ok = [s for s in sweep if s["recall"] is not None and s["recall"] >= TARGETS["recall"]]
    best = min(ok, key=lambda s: (s["false_positive_rate"], -s["threshold"])) if ok else None

    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump({"mode": "clip", "main": m, "roc_auc": auc, "uncertain_excluded": excluded,
                   "threshold_for_recall_target": best["threshold"] if best else None}, f, indent=2)
    write_sweep(os.path.join(args.out, "sweep.csv"), sweep)
    with open(os.path.join(args.out, "errors.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["type", "clip_id", "score", "negative_subtype"])
        for c, (is_fight, sub) in sorted(labels.items(), key=lambda kv: -scores[kv[0]]):
            pred = scores[c] >= args.threshold
            if is_fight and not pred:
                w.writerow(["missed_fight", c, scores[c], ""])
            elif pred and not is_fight:
                w.writerow(["false_alarm", c, scores[c], sub])

    print(f"\n=== CLIP mode, threshold {args.threshold} ===")
    print(f"Clips scored: {m['clips']}  (fight {m['tp'] + m['fn']}, non-fight {m['fp'] + m['tn']}; "
          f"uncertain excluded: {excluded})")
    print(f"TP {m['tp']}  FP {m['fp']}  FN {m['fn']}  TN {m['tn']}")
    print(f"Precision {fmt(m['precision'])}   Recall {fmt(m['recall'])}   F1 {fmt(m['f1'])}   "
          f"Accuracy {fmt(m['accuracy'])}")
    print(f"False positive rate {fmt(m['false_positive_rate'])}   ROC-AUC {fmt(auc)}")
    if m["fp_rate_by_subtype"]:
        print("\nFalse positives by non-fight subtype:")
        for k, v in m["fp_rate_by_subtype"].items():
            print(f"  {k:18s} {v['false_positives']}/{v['clips']}  ({v['rate']:.2f})")
    else:
        print("\n(no negative_subtype values filled -> no per-subtype breakdown)")
    if best:
        print(f"\nLowest false-positive rate with recall >= {TARGETS['recall']:.0%}: "
              f"threshold {best['threshold']:.2f} (FPR {fmt(best['false_positive_rate'])})")
    else:
        print(f"\nNo threshold reaches recall >= {TARGETS['recall']:.0%}.")
    print("\nThreshold sweep:")
    print("thr    prec   recall  f1     FPR    acc")
    for s in sweep:
        print(f"{s['threshold']:.2f}  {fmt(s['precision']):>5}  {fmt(s['recall']):>6}  {fmt(s['f1']):>5}  "
              f"{fmt(s['false_positive_rate']):>5}  {fmt(s['accuracy']):>5}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("labels")
    ap.add_argument("preds")
    ap.add_argument("--mode", choices=["clip", "event"], default="event")
    ap.add_argument("--threshold", type=float, default=0.5, help="score cut-off for the main result (default 0.5)")
    ap.add_argument("--min-overlap", type=float, default=0.5, help="event mode: seconds of overlap (default 0.5)")
    ap.add_argument("--tolerance", type=float, default=2.0, help="event mode: +- seconds around a fight (default 2, F1.1)")
    ap.add_argument("--allow-missing", action="store_true", help="clip mode: drop labelled clips with no prediction")
    ap.add_argument("--out", default="fight_eval_out", help="output folder")
    args = ap.parse_args()
    (run_clip if args.mode == "clip" else run_event)(args)
    print(f"\nFiles written to {args.out}/: summary.json, sweep.csv, errors.csv")
    print("Note: choose the threshold on validation data, then report test numbers at that fixed threshold.")


if __name__ == "__main__":
    main()
