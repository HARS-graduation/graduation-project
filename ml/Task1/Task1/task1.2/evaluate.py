"""MOT evaluation (MOTA, IDF1-free minimal version: MOTA, ID switches, FP, FN, precision/recall).
Usage: python evaluate.py gt.txt pred.txt   (IoU threshold = 0.5)
Official numbers (IDF1, MOTP, MT/ML): use motmetrics in Colab (see the notebook, same IoU=0.5)."""
import sys, numpy as np, pandas as pd
from scipy.optimize import linear_sum_assignment

def load(p): return pd.read_csv(p, header=None, usecols=range(6), names=['f','id','x','y','w','h'])
def iou(a, b):
    ax2, ay2, bx2, by2 = a[:,0]+a[:,2], a[:,1]+a[:,3], b[:,0]+b[:,2], b[:,1]+b[:,3]
    iw = np.clip(np.minimum(ax2[:,None], bx2[None]) - np.maximum(a[:,0][:,None], b[:,0][None]), 0, None)
    ih = np.clip(np.minimum(ay2[:,None], by2[None]) - np.maximum(a[:,1][:,None], b[:,1][None]), 0, None)
    I = iw*ih
    return I / ((a[:,2]*a[:,3])[:,None] + (b[:,2]*b[:,3])[None] - I)

def evaluate(gt_path, pred_path, thr=0.5):
    gt, pr = load(gt_path), load(pred_path); last = {}; tp = fp = fn = sw = 0
    for f in sorted(set(gt.f) | set(pr.f)):
        g, p = gt[gt.f==f], pr[pr.f==f]
        if len(g)==0: fp += len(p); continue
        if len(p)==0: fn += len(g); continue
        M = iou(g[['x','y','w','h']].values, p[['x','y','w','h']].values)
        r, c = linear_sum_assignment(-M); m = [(i,j) for i,j in zip(r,c) if M[i,j] >= thr]
        tp += len(m); fn += len(g)-len(m); fp += len(p)-len(m)
        for i, j in m:
            gid, pid = g.id.iloc[i], p.id.iloc[j]
            if gid in last and last[gid] != pid: sw += 1
            last[gid] = pid
    n = len(gt); res = dict(GT_boxes=n, TP=tp, FP=fp, FN=fn, ID_switches=sw,
        MOTA=round(1-(fp+fn+sw)/n, 4), Precision=round(tp/max(1,tp+fp), 4), Recall=round(tp/max(1,tp+fn), 4))
    return res

if __name__ == '__main__': print(evaluate(sys.argv[1], sys.argv[2]))
