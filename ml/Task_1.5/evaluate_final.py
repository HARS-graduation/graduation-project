"""Task 1.5 — evaluate the final pipeline output (tracking_output.json) against the ground truth.
Usage: python evaluate_final.py gt.txt tracking_output.json [frame_offset=3] [min_h=80]
 - converts bbox xyxy @848x464 -> MOT xywh @1280x720 (x/y scaled separately)
 - frame_offset: pipeline frame k == GT frame k+offset (we measured 3: the pipeline video lacks the first 3 frames)
 - GT is cut to the frames the pipeline covers. Matching: IoU>=0.5. Same definitions as motmetrics (checked on Task 1.3 numbers)."""
import sys, json, numpy as np, pandas as pd
from scipy.optimize import linear_sum_assignment

def iou(a, b):
    iw = np.clip(np.minimum(a[:,0,None]+a[:,2,None], b[None,:,0]+b[None,:,2]) - np.maximum(a[:,0,None], b[None,:,0]), 0, None)
    ih = np.clip(np.minimum(a[:,1,None]+a[:,3,None], b[None,:,1]+b[None,:,3]) - np.maximum(a[:,1,None], b[None,:,1]), 0, None)
    I = iw*ih; return I / ((a[:,2]*a[:,3])[:,None] + (b[:,2]*b[:,3])[None] - I)

def load_pipeline(path, offset=3, W=1280, H=720):
    a = json.load(open(path)); sx, sy = W/a[0]['frame_width'], H/a[0]['frame_height']; rows = []
    for fr in a:
        for t in fr['tracks']:
            x1, y1, x2, y2 = t['bbox']
            rows.append((fr['frame_id']+offset, t['track_id'], x1*sx, y1*sy, (x2-x1)*sx, (y2-y1)*sy))
    return pd.DataFrame(rows, columns=['f','id','x','y','w','h'])

def evaluate(gt, pr, thr=0.5):
    tp = fp = fn = sw = frag = 0; last = {}; prev = {}; pair = {}; allpair = {}; hit = {}
    for f in sorted(gt.f.unique()):
        g = gt[gt.f==f]; p = pr[pr.f==f]; matched = set()
        if len(p):
            M = iou(g[['x','y','w','h']].values, p[['x','y','w','h']].values)
            r, c = linear_sum_assignment(-M); m = [(i,j) for i,j in zip(r,c) if M[i,j] >= thr]
            tp += len(m); fn += len(g)-len(m); fp += len(p)-len(m)
            for i, j in m:
                gid, pid = g.id.iloc[i], p.id.iloc[j]; matched.add(gid); hit[gid] = hit.get(gid, 0)+1
                if gid in last and last[gid] != pid: sw += 1
                last[gid] = pid
            for a_, b_ in zip(*np.where(M >= thr)):
                k = (g.id.iloc[a_], p.id.iloc[b_]); allpair[k] = allpair.get(k, 0)+1
        else: fn += len(g)
        for gid in g.id:
            if prev.get(gid) and gid not in matched: frag += 1
            prev[gid] = gid in matched
    gids = sorted(gt.id.unique()); pids = sorted(pr.id.unique()); W = np.zeros((len(gids), len(pids)))
    for (a_, b_), n in allpair.items(): W[gids.index(a_), pids.index(b_)] = n
    r, c = linear_sum_assignment(-W); idtp = W[r,c].sum(); tot = gt.groupby('id').size()
    ratio = {i: hit.get(i, 0)/tot[i] for i in gids}
    return dict(GT=len(gt), PRED=len(pr), TP=tp, FP=fp, FN=fn, ID_switches=sw, Frag=frag,
                MOTA=round(1-(fp+fn+sw)/len(gt), 4), IDF1=round(2*idtp/(len(gt)+len(pr)), 4),
                IDP=round(idtp/len(pr), 4), IDR=round(idtp/len(gt), 4),
                MT=sum(v >= .8 for v in ratio.values()), ML=sum(v <= .2 for v in ratio.values()), pred_ids=len(pids))

if __name__ == '__main__':
    off = int(sys.argv[3]) if len(sys.argv) > 3 else 3; min_h = float(sys.argv[4]) if len(sys.argv) > 4 else 80
    gt = pd.read_csv(sys.argv[1], header=None).iloc[:, :6]; gt.columns = ['f','id','x','y','w','h']
    pr = load_pipeline(sys.argv[2], off); pr = pr[(pr.h >= min_h) & (pr.f.between(1, gt.f.max()))]
    gt = gt[gt.f > off]; print(evaluate(gt, pr))
