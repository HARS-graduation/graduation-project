import json, sys
src, out, sx, sy, off = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4]), int(sys.argv[5])
rows = []
for line in open(src):
    d = json.loads(line)
    f = d['frame_id'] + off
    for t in d['tracks']:
        x1, y1, x2, y2 = t['bbox']
        rows.append(f"{f},{t['track_id']},{x1*sx:.1f},{y1*sy:.1f},{(x2-x1)*sx:.1f},{(y2-y1)*sy:.1f},{t['confidence']:.3f},-1,-1,-1")
open(out, 'w').write('\n'.join(rows))
print(len(rows), 'rows')
