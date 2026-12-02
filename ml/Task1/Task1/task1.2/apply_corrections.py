"""
apply_corrections.py — fix the IDs by code (no CVAT)
Usage: python apply_corrections.py gt_in.txt gt_out.txt
Edit RULES only. Each line: (original_id, from_frame, to_frame, person_name)
person_name = any name you choose; the same name = the same person. None = delete.
"""
import sys, pandas as pd, numpy as np

RULES = [
  (1,   1, 289, 'olive_cap_woman'), (39, 1, 999, 'olive_cap_woman'), (1, 290, 999, 'unknown_1_tail'),
  (2,   1, 999, 'black_bag_woman'), (5, 156, 198, 'black_bag_woman'),
  (5,   1, 155, 'blue_child'),      (5, 199, 248, 'blue_child'),
  (5, 249, 999, 'backpack_man'),    (12, 1, 167, 'backpack_man'),
  (12, 168, 999, 'maroon_woman'),   (41, 1, 999, 'maroon_woman'), (10, 68, 177, 'maroon_woman'),
  (10,  1,  67, 'unknown_10_start'),
  (10, 178, 224, 'red_child'),      (11, 1, 999, 'red_child'),
  (10, 225, 999, 'yellow_vest_B'),
  (8,   1, 105, 'red_backpack_kid'), (24, 194, 217, 'red_backpack_kid'), (29, 221, 275, 'red_backpack_kid'),
  (8, 106, 999, 'green_vest_man'),  (15, 1, 999, 'green_vest_man'),
  # ID4 and ID9 swapped with each other at frame ~117 and swapped back at ~281
  (4,   1, 116, 'red_cap_kid'),  (4, 117, 280, 'white_jacket_woman'), (4, 281, 999, 'red_cap_kid'),
  (9,   1, 116, 'white_jacket_woman'), (9, 117, 999, 'red_cap_kid'), (42, 1, 999, 'white_jacket_woman'),
  (16, 1, 217, 'white_puffer_woman'), (24, 218, 999, 'white_puffer_woman'),
  (16, 218, 999, 'grey_hoodie_man'), (22, 319, 999, 'grey_hoodie_man'), (31, 1, 999, 'grey_hoodie_man'),
  (22,  1, 318, 'yellow_sweater_woman'),
  (14, 1, 999, None),               # duplicate box on the same person as ID 12
]
MAX_GAP = 45   # fill gaps of up to 45 frames (1.5 s) by interpolation

def run(gt_in, gt_out):
    d = pd.read_csv(gt_in, header=None).iloc[:, :6]; d.columns = ['f','id','x','y','w','h']
    def person(r):
        for i, lo, hi, p in RULES:
            if r.id == i and lo <= r.f <= hi: return p if p else '__drop__'
        return f'ID{int(r.id)}'
    d['p'] = d.apply(person, axis=1); d = d[d.p != '__drop__']
    n_dup = d.duplicated(['f','p']).sum()
    d = d.sort_values(['f','p']).drop_duplicates(['f','p'])      # if two persons were merged into the same frame: keep one
    out = []
    for p, g in d.groupby('p'):
        g = g.set_index('f').sort_index(); full = []
        fs = g.index.to_list()
        for a, b in zip(fs[:-1], fs[1:]):
            full.append(a)
            if 1 < b - a <= MAX_GAP + 1:
                for k in range(a+1, b):
                    full.append(k)
        full.append(fs[-1])
        g2 = g[['x','y','w','h']].reindex(sorted(set(full))).interpolate()
        g2['p'] = p; out.append(g2.reset_index())
    r = pd.concat(out)
    order = {p: n+1 for n, p in enumerate(r.groupby('p').f.min().sort_values(kind='stable').index)}
    r['id'] = r.p.map(order); r = r.sort_values(['f','id'])
    with open(gt_out, 'w') as fh:
        for _, x in r.iterrows():
            fh.write(f'{int(x.f)},{int(x.id)},{x.x:.1f},{x.y:.1f},{x.w:.1f},{x.h:.1f},1,1,1\n')
    print(f'before: {len(d)+n_dup} boxes | after: {len(r)} boxes, {r.id.nunique()} persons | dup removed: {n_dup}')
    print(pd.DataFrame({'person': list(order), 'new_id': list(order.values())}).assign(
        frames=lambda t: t.person.map(r.groupby('p').f.count()), first=lambda t: t.person.map(r.groupby('p').f.min()),
        last=lambda t: t.person.map(r.groupby('p').f.max())).to_string(index=False))

if __name__ == '__main__': run(sys.argv[1], sys.argv[2])
