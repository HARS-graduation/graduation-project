"""analyze_errors.py - Task 1.4: tracking error analysis (ID switches, lost tracks, fragmentation).

Usage:
    python analyze_errors.py gt.txt pred.txt out_dir [--min-frame 1] [--frames-dir img1] [--iou 0.5]

Both files are MOT format (frame,id,x,y,w,h,...). Frames must be 1-based and use the same numbering.
Outputs in out_dir: switches.csv, miss_runs.csv, per_person.csv, summary.json, switch_examples.jpg (if --frames-dir).
Matching follows the MOT-challenge logic: a GT person keeps its previous prediction ID as long as IoU >= threshold.
"""
import sys, os, json, argparse
import numpy as np, pandas as pd
from scipy.optimize import linear_sum_assignment


def load(p):
    return pd.read_csv(p, header=None, usecols=range(6), names=['f', 'id', 'x', 'y', 'w', 'h'])


def iou_mat(a, b):
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    ax2, ay2, bx2, by2 = a[:, 0] + a[:, 2], a[:, 1] + a[:, 3], b[:, 0] + b[:, 2], b[:, 1] + b[:, 3]
    iw = np.clip(np.minimum(ax2[:, None], bx2[None]) - np.maximum(a[:, 0][:, None], b[:, 0][None]), 0, None)
    ih = np.clip(np.minimum(ay2[:, None], by2[None]) - np.maximum(a[:, 1][:, None], b[:, 1][None]), 0, None)
    inter = iw * ih
    return inter / ((a[:, 2] * a[:, 3])[:, None] + (b[:, 2] * b[:, 3])[None] - inter + 1e-9)


def analyze(gt, pr, thr=0.5):
    frames = sorted(gt.f.unique())
    last_match, last_frame, pred_last_gt = {}, {}, {}
    prev_matched = set()
    switches, pair_counts = [], {}
    fp = fn = tp = 0
    miss_state = {}          # gt id -> [start, n, n_overlap]
    miss_runs, frag = [], {}
    matched_frames = {g: 0 for g in gt.id.unique()}
    for f in frames:
        g = gt[gt.f == f]; p = pr[pr.f == f]
        G = g[['x', 'y', 'w', 'h']].values; P = p[['x', 'y', 'w', 'h']].values
        gids = g.id.tolist(); pids = p.id.tolist()
        M = iou_mat(G, P)
        GG = iou_mat(G, G); np.fill_diagonal(GG, 0)
        matches, usedg, usedp = {}, set(), set()
        for i, gid in enumerate(gids):                      # keep previous association first
            pid = last_match.get(gid)
            if pid in pids:
                j = pids.index(pid)
                if M[i, j] >= thr and j not in usedp:
                    matches[i] = j; usedg.add(i); usedp.add(j)
        ri = [i for i in range(len(gids)) if i not in usedg]; cj = [j for j in range(len(pids)) if j not in usedp]
        if ri and cj:
            sub = M[np.ix_(ri, cj)]
            r, c = linear_sum_assignment(-sub)
            for a, b in zip(r, c):
                if sub[a, b] >= thr:
                    matches[ri[a]] = cj[b]
        tp += len(matches); fp += len(pids) - len(matches); fn += len(gids) - len(matches)
        for i, gid in enumerate(gids):
            overlap = float(GG[i].max()) if len(gids) > 1 else 0.0
            if i in matches:
                pid = pids[matches[i]]
                matched_frames[gid] += 1
                pair_counts[(gid, pid)] = pair_counts.get((gid, pid), 0) + 1
                if gid in miss_state:                       # miss run ends
                    s, n, no = miss_state.pop(gid)
                    miss_runs.append(dict(gt_id=gid, start=s, end=s + n - 1, length=n, overlap_frac=round(no / n, 2)))
                    frag[gid] = frag.get(gid, 0) + 1
                if gid in last_match and last_match[gid] != pid:
                    gap = f - last_frame[gid] - 1
                    prev = pred_last_gt.get(pid)
                    if prev and prev[0] != gid and f - prev[1] <= 10:
                        kind = 'identity_transfer'           # new ID was just following another person
                    elif gap >= 3:
                        kind = 'lost_then_new_id'            # tracker lost the person, came back with another ID
                    else:
                        kind = 'quick_reassign'              # ID changed with no gap
                    switches.append(dict(frame=f, gt_id=gid, old_pred=last_match[gid], new_pred=pid, gap_frames=gap,
                                         kind=kind, near_other_person=overlap > 0.2, max_overlap=round(overlap, 2),
                                         took_over_from_gt=(prev[0] if kind == 'identity_transfer' else None)))
                last_match[gid] = pid; last_frame[gid] = f; pred_last_gt[pid] = (gid, f)
            else:
                st = miss_state.setdefault(gid, [f, 0, 0])
                st[1] += 1; st[2] += int(overlap > 0.2)
        for gid in list(miss_state):                         # person left the GT this frame
            if gid not in gids:
                s, n, no = miss_state.pop(gid)
                miss_runs.append(dict(gt_id=gid, start=s, end=s + n - 1, length=n, overlap_frac=round(no / n, 2), ended_by='gt_ends'))
    for gid, (s, n, no) in miss_state.items():
        miss_runs.append(dict(gt_id=gid, start=s, end=s + n - 1, length=n, overlap_frac=round(no / n, 2), ended_by='video_ends'))
    sw = pd.DataFrame(switches); mr = pd.DataFrame(miss_runs)
    # IDF1 (global ID assignment)
    gl = sorted(gt.id.unique()); pl = sorted(pr.id.unique())
    C = np.zeros((len(gl), len(pl)))
    for (a, b), n in pair_counts.items():
        C[gl.index(a), pl.index(b)] = n
    r, c = linear_sum_assignment(-C)
    idtp = C[r, c].sum(); n_gt, n_pr = len(gt), len(pr)
    idf1 = 2 * idtp / (n_gt + n_pr)
    rows = []
    for gid in gl:
        sub = gt[gt.id == gid]
        used = {b for (a, b) in pair_counts if a == gid}
        rows.append(dict(gt_id=gid, gt_frames=len(sub), matched_frames=matched_frames[gid],
                         miss_rate=round(1 - matched_frames[gid] / len(sub), 3), distinct_pred_ids=len(used),
                         id_switches=int((sw.gt_id == gid).sum()) if len(sw) else 0, fragmentations=frag.get(gid, 0)))
    pp = pd.DataFrame(rows)
    summary = dict(gt_boxes=int(n_gt), pred_boxes=int(n_pr), TP=int(tp), FP=int(fp), FN=int(fn),
                   ID_switches=len(sw), fragmentations=int(sum(frag.values())),
                   MOTA=round(1 - (fp + fn + len(sw)) / n_gt, 4), IDF1=round(float(idf1), 4),
                   gt_people=len(gl), pred_ids=len(pl))
    if len(sw):
        summary['switch_kinds'] = sw.kind.value_counts().to_dict()
        summary['switches_near_other_person'] = int(sw.near_other_person.sum())
    return sw, mr, pp, summary


def draw_examples(sw, gt, pr, frames_dir, out_path, n=6):
    import cv2
    rows = []
    for _, s in sw.sort_values('max_overlap', ascending=False).head(n).iterrows() if len(sw) else []:
        f, gid = int(s.frame), int(s.gt_id)
        gbox = gt[(gt.f == f) & (gt.id == gid)].iloc[0]
        cx, cy = int(gbox.x + gbox.w / 2), int(gbox.y + gbox.h / 2)
        pair = []
        for ff, tag in ((max(1, f - 8), 'before'), (f, 'switch')):
            im = cv2.imread(os.path.join(frames_dir, f'{ff:06d}.jpg'))
            for q in pr[pr.f == ff].itertuples():
                col = (0, 255, 255) if q.id in (s.old_pred, s.new_pred) else (200, 200, 200)
                cv2.rectangle(im, (int(q.x), int(q.y)), (int(q.x + q.w), int(q.y + q.h)), col, 2)
                cv2.putText(im, f'P{int(q.id)}', (int(q.x), int(q.y) - 5), 0, 0.8, col, 2)
            gg = gt[(gt.f == ff) & (gt.id == gid)]
            for q in gg.itertuples():
                cv2.rectangle(im, (int(q.x), int(q.y)), (int(q.x + q.w), int(q.y + q.h)), (0, 255, 0), 3)
            h, w = im.shape[:2]
            x0 = int(np.clip(cx - 260, 0, max(0, w - 520))); y0 = int(np.clip(cy - 300, 0, max(0, h - 600)))
            crop = im[y0:y0 + 600, x0:x0 + 520].copy()
            cv2.putText(crop, f'{tag} f={ff}  GT{gid} (green)', (8, 28), 0, 0.8, (0, 0, 255), 2)
            pair.append(crop)
        rows.append(np.hstack(pair))
        cv2.putText(rows[-1], f"{s.kind}: P{int(s.old_pred)} -> P{int(s.new_pred)}", (8, 585), 0, 0.8, (255, 0, 255), 2)
    if rows:
        cv2.imwrite(out_path, np.vstack(rows))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('gt'); ap.add_argument('pred'); ap.add_argument('out')
    ap.add_argument('--min-frame', type=int, default=1); ap.add_argument('--frames-dir'); ap.add_argument('--iou', type=float, default=0.5)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    gt, pr = load(a.gt), load(a.pred)
    gt, pr = gt[gt.f >= a.min_frame], pr[pr.f >= a.min_frame]
    sw, mr, pp, summ = analyze(gt, pr, a.iou)
    sw.to_csv(f'{a.out}/switches.csv', index=False); mr.to_csv(f'{a.out}/miss_runs.csv', index=False)
    pp.to_csv(f'{a.out}/per_person.csv', index=False)
    json.dump(summ, open(f'{a.out}/summary.json', 'w'), indent=1, ensure_ascii=False)
    if a.frames_dir:
        draw_examples(sw, gt, pr, a.frames_dir, f'{a.out}/switch_examples.jpg')
    print(json.dumps(summ, indent=1, ensure_ascii=False))
