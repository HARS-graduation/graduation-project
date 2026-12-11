#!/usr/bin/env python3
"""
fight_data.py — data tools for the Fight Detection plan (F1.2 inspection, F1.3 preparation).

Subcommands (run in order):
  manifest  Scan a folder of videos and write manifest.csv        (F1.2)
  inspect   Read every video: fps/size/duration/brightness, sample frames, review sheet (F1.2)
  review-summary  Summarize the hand-filled review sheet (hard negatives, people, night) (F1.2)
  intervals Merge fight start/end annotations into the manifest (long videos) (F1.3)
  cut       Turn the manifest into labeled 5 s clips (clips.csv)   (F1.3)
  split     Train/val/test split BY SOURCE VIDEO                  (F1.3)
  validate  Check the result (no leakage, labels, balance)         (F1.3)
  grid      Numbered contact sheet of random clips, for manual review (F1.2)
  report    Write inspection_results.md from the inspect/split outputs  (F1.2/F1.3)

Label rules come from F1.1:  clip is `fight` if fight is visible >= MIN_FIGHT_S inside it,
`non_fight` if no overlap with any fight interval, otherwise `uncertain` (excluded from metrics).

Needs: numpy, pandas, opencv-python (cv2). `cut --write` also needs ffmpeg on PATH.
"""
import argparse, json, os, re, subprocess, sys
import numpy as np, pandas as pd

VIDEO_EXT = ('.mp4', '.avi', '.mov', '.mkv', '.webm')
MIN_FIGHT_S = 2.0           # F1.1: fight must be visible >= 2 s inside the clip
LABELS = {'fight', 'non_fight', 'uncertain'}
SUBTYPES = {'hug', 'sport', 'dance', 'crowd', 'play', 'fall_or_accident', 'normal', ''}
MANIFEST_COLS = ['source_video', 'path', 'source_dataset', 'kind', 'label', 'negative_subtype',
                 'fight_intervals', 'official_split', 'view', 'license_ok', 'group_id']


# ---------------------------------------------------------------- helpers
def with_group(df):
    """add column grp = original-video id (group_id if present, else source_video); splitting and leakage checks use it"""
    df = df.copy()
    df['grp'] = df['group_id'].where(df['group_id'].astype(str) != '', df['source_video']) if 'group_id' in df.columns else df['source_video']
    return df

def video_info(path):
    import cv2
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        return None
    fps = cap.get(cv2.CAP_PROP_FPS) or 0
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    if fps <= 0 or n <= 0 or w <= 0:
        return None
    return dict(fps=round(fps, 3), frames=n, width=w, height=h, duration_s=round(n / fps, 3))


def parse_intervals(s):
    """'12.0-18.5;40-45' -> [(12.0, 18.5), (40.0, 45.0)]"""
    out = []
    if isinstance(s, str) and s.strip():
        for part in s.split(';'):
            a, b = part.split('-')
            out.append((float(a), float(b)))
    return out


def overlap(a0, a1, intervals):
    """total seconds of [a0,a1] covered by the (non-overlapping) fight intervals"""
    return sum(max(0.0, min(a1, e) - max(a0, s)) for s, e in intervals)


def guess_label(parts):
    low = [p.lower() for p in parts]
    if any(k in p for p in low for k in ('nonfight', 'non_fight', 'non-fight', 'nonviolence', 'non_violence', 'normal', 'nofight')):
        return 'non_fight'
    if any(k in p for p in low for k in ('fight', 'violence', 'violent')):
        return 'fight'
    return ''


# ---------------------------------------------------------------- manifest
def cmd_manifest(a):
    rows = []
    for root, _, files in os.walk(a.root):
        for f in sorted(files):
            if not f.lower().endswith(VIDEO_EXT):
                continue
            full = os.path.join(root, f)
            rel = os.path.relpath(full, a.root)
            parts = rel.split(os.sep)[:-1]
            low = [p.lower() for p in parts]
            split = next((p for p in low if p in ('train', 'val', 'valid', 'test')), '')
            stem = os.path.splitext(f)[0]
            gid = f'{a.dataset}:' + (re.sub(a.group_regex, '', stem) if a.group_regex else os.path.splitext(rel)[0].replace(os.sep, '/'))
            rows.append(dict(group_id=gid, source_video=f'{a.dataset}:{os.path.splitext(rel)[0].replace(os.sep, "/")}',
                             path=full, source_dataset=a.dataset, kind=a.kind,
                             label=guess_label(parts) if a.kind == 'clip' else '',
                             negative_subtype='', fight_intervals='', official_split={'valid': 'val'}.get(split, split),
                             view=a.view, license_ok=a.license_ok))
    df = pd.DataFrame(rows, columns=MANIFEST_COLS)
    df.to_csv(a.out, index=False)
    print(f'{len(df)} videos -> {a.out}')
    if len(df):
        print(df.groupby(['official_split', 'label']).size().to_string())
    if a.kind == 'long':
        print('NOTE: long videos need fight_intervals filled in ("start-end;start-end", seconds) before `cut`.')


# ---------------------------------------------------------------- inspect
def cmd_inspect(a):
    import cv2
    m = pd.read_csv(a.manifest).fillna('')
    infos, bad = [], []
    for _, r in m.iterrows():
        i = video_info(r['path'])
        if i is None:
            bad.append(r['path']); continue
        cap = cv2.VideoCapture(r['path']); cap.set(cv2.CAP_PROP_POS_FRAMES, i['frames'] // 2)
        ok, fr = cap.read(); cap.release()
        i['brightness'] = round(float(cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY).mean()), 1) if ok else -1
        infos.append({**r.to_dict(), **i})
    d = pd.DataFrame(infos)
    os.makedirs(a.out, exist_ok=True)
    rep = dict(videos=len(m), unreadable=len(bad), unreadable_files=bad[:50])
    if len(d):
        d['res'] = d.width.astype(str) + 'x' + d.height.astype(str)
        rep['by_dataset_label'] = d.groupby(['source_dataset', 'label']).size().rename('n').reset_index().to_dict('records')
        rep['duration_s'] = d.duration_s.describe().round(2).to_dict()
        rep['fps_values'] = d.fps.round(0).value_counts().to_dict()
        rep['top_resolutions'] = d.res.value_counts().head(8).to_dict()
        rep['short_clips_lt_2s'] = int((d.duration_s < 2).sum())
        rep['low_res_height_lt_240'] = int((d.height < 240).sum())
        rep['dark_share_brightness_lt_60'] = round(float(((d.brightness >= 0) & (d.brightness < 60)).mean()), 3)
        rev = pd.concat([g.sample(min(a.review_n, len(g)), random_state=0) for _, g in d.groupby('label')])
        rev = rev[['source_video', 'path', 'source_dataset', 'label']].assign(negative_subtype='', num_people='', night='', notes='')
        rev.to_csv(os.path.join(a.out, 'review_sample.csv'), index=False)
        d.drop(columns=['res']).to_csv(os.path.join(a.out, 'video_stats.csv'), index=False)
        rng = np.random.RandomState(0)
        for lab in sorted(set(d.label)):
            sub = d[d.label == lab]
            pick = sub.sample(min(a.samples, len(sub)), random_state=0)
            tiles = []
            for _, r in pick.iterrows():
                cap = cv2.VideoCapture(r['path']); cap.set(cv2.CAP_PROP_POS_FRAMES, r['frames'] // 2)
                ok, fr = cap.read(); cap.release()
                if ok: tiles.append(cv2.resize(fr, (320, 180)))
            if tiles:
                while len(tiles) % 4: tiles.append(np.zeros_like(tiles[0]))
                grid = np.vstack([np.hstack(tiles[k:k + 4]) for k in range(0, len(tiles), 4)])
                cv2.imwrite(os.path.join(a.out, f'samples_{lab or "unlabeled"}.jpg'), grid)
    json.dump(rep, open(os.path.join(a.out, 'dataset_report.json'), 'w'), indent=2, default=str)
    print(json.dumps(rep, indent=2, default=str))


# ---------------------------------------------------------------- cut
def cmd_cut(a):
    m = pd.read_csv(a.manifest).fillna('')
    rng = np.random.RandomState(a.seed)
    out_rows, skipped = [], []
    for _, r in m.iterrows():
        info = video_info(r['path'])
        if info is None:
            skipped.append(r['path']); continue
        d = info['duration_s']
        base = dict(group_id=r.get('group_id', '') or r['source_video'], source_video=r['source_video'], source_dataset=r['source_dataset'], negative_subtype=r['negative_subtype'],
                    num_people='', view=r['view'], quality_note='', license_ok=r['license_ok'], official_split=r['official_split'])
        if r['kind'] == 'clip':        # already a short clip: index it as is
            lab = r['label']
            out_rows.append({**base, 'clip_id': r['source_video'], 'start_s': 0.0, 'end_s': d, 'label': lab,
                             'fight_overlap_s': d if lab == 'fight' else 0.0, 'clip_path': r['path']})
            continue
        iv = parse_intervals(r['fight_intervals'])
        starts = np.arange(0, d - a.window + 1e-6, a.stride)
        rows = []
        for s in starts:
            e = s + a.window; ov = overlap(s, e, iv)
            lab = 'fight' if ov >= MIN_FIGHT_S else ('non_fight' if ov == 0 else 'uncertain')
            rows.append({**base, 'clip_id': f'{r["source_video"]}@{s:.1f}', 'start_s': round(float(s), 2), 'end_s': round(float(e), 2),
                         'label': lab, 'fight_overlap_s': round(ov, 2), 'clip_path': ''})
        neg = [x for x in rows if x['label'] == 'non_fight']
        if a.max_neg_per_video and len(neg) > a.max_neg_per_video:   # keep the table balanced and small
            keep = set(rng.choice(len(neg), a.max_neg_per_video, replace=False))
            drop = {id(x) for k, x in enumerate(neg) if k not in keep}
            rows = [x for x in rows if id(x) not in drop]
        if a.stride < a.window:   # overlapping windows: a dedicated stride for training is fine, but note it
            pass
        out_rows += rows
    df = pd.DataFrame(out_rows)
    if a.write and len(df):
        os.makedirs(a.clips_dir, exist_ok=True)
        for i, r in df.iterrows():
            if r['clip_path']: continue
            src = m.loc[m.source_video == r['source_video'], 'path'].iloc[0]
            dst = os.path.join(a.clips_dir, r['clip_id'].replace(':', '_').replace('/', '_').replace('@', '_at_') + '.mp4')
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', str(r['start_s']), '-t', str(a.window), '-i', src,
                            '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', dst], check=True)
            df.at[i, 'clip_path'] = dst
    df.to_csv(a.out, index=False)
    print(f'{len(df)} clips -> {a.out}   (skipped unreadable videos: {len(skipped)})')
    if len(df):
        print(df.groupby('label').size().to_string())


# ---------------------------------------------------------------- split
def assign_groups(groups, ratios, rng):
    """groups: list of (group_id, n_clips). Greedy fill of the split that is furthest below its target size."""
    total = sum(n for _, n in groups)
    target = {k: v * total for k, v in ratios.items()}; filled = {k: 0 for k in ratios}; out = {}
    order = list(range(len(groups))); rng.shuffle(order)
    for i in order:
        g, n = groups[i]
        k = max(ratios, key=lambda s: target[s] - filled[s])
        out[g] = k; filled[k] += n
    return out


def cmd_split(a):
    df = pd.read_csv(a.clips).fillna('')
    rng = np.random.RandomState(a.seed)
    ratios = dict(zip(('train', 'val', 'test'), a.ratios))
    if a.map_official:                         # e.g. 'test=val' when a dataset's own held-out part should be our validation set
        mp = dict(x.split('=') for x in a.map_official.split(','))
        df['official_split'] = df.official_split.replace(mp)
    df = with_group(df)
    df['split'] = ''
    df.loc[df.label == 'uncertain', 'split'] = 'excluded'
    use = df.split == ''
    if a.holdout_dataset:                      # cross-dataset test: a whole dataset goes to test
        df.loc[use & (df.source_dataset == a.holdout_dataset), 'split'] = 'test'
        use = df.split == ''
    if a.use_official:                         # keep the dataset's own train/val split when it has one
        for sp in ('train', 'val', 'test'):
            df.loc[use & (df.official_split == sp), 'split'] = sp
        use = df.split == ''
    rest = df[use]
    if len(rest):
        has_fight = rest.groupby('grp').label.apply(lambda s: (s == 'fight').any())
        cnt = rest.groupby('grp').size()
        mapping = {}
        for flag in (True, False):             # stratify by "this source contains a fight"
            ids = [(g, int(cnt[g])) for g in has_fight.index[has_fight == flag]]
            mapping.update(assign_groups(ids, ratios, rng))
        df.loc[use, 'split'] = df.loc[use, 'grp'].map(mapping)
    df = df.drop(columns='grp')
    df.to_csv(a.out, index=False)
    for sp in ('train', 'val', 'test'):
        df[df.split == sp].to_csv(os.path.splitext(a.out)[0] + f'_{sp}.csv', index=False)
    print(df.groupby(['split', 'label']).size().unstack(fill_value=0).to_string())


# ---------------------------------------------------------------- validate
def cmd_validate(a):
    df = pd.read_csv(a.clips).fillna('')
    df = with_group(df)
    problems, notes = [], []
    if not set(df.label) <= LABELS: problems.append(f'unknown labels: {set(df.label) - LABELS}')
    if not set(df.negative_subtype) <= SUBTYPES: problems.append(f'unknown negative_subtype: {set(df.negative_subtype) - SUBTYPES}')
    if (df.clip_id.duplicated()).any(): problems.append('duplicate clip_id')
    used = df[~df.split.isin(['excluded', ''])]
    if (df.split == '').any(): problems.append(f'{(df.split == "").sum()} clips have no split')
    leak = used.groupby('grp').split.nunique()
    if (leak > 1).any(): problems.append(f'LEAKAGE: {int((leak > 1).sum())} source videos (original videos, group_id) appear in more than one split: {list(leak[leak > 1].index[:5])}')
    if (used.label == 'uncertain').any(): problems.append('uncertain clips are inside train/val/test')
    bad_dur = used[(used.end_s - used.start_s) < 1.0]
    if len(bad_dur): problems.append(f'{len(bad_dur)} clips shorter than 1 s')
    if (used.license_ok.astype(str).str.lower().isin(['no', 'unknown', ''])).any():
        notes.append('some clips have license_ok = no/unknown/empty: keep them out of the public repo')
    for sp in ('train', 'val', 'test'):
        s = used[used.split == sp]
        if len(s) == 0:
            (notes if sp in a.allow_empty else problems).append(f'split {sp} is empty' + (' (allowed)' if sp in a.allow_empty else '')); continue
        frac = (s.label == 'fight').mean(); notes.append(f'{sp}: {len(s)} clips, {len(set(s.grp))} source videos, fight share {frac:.2f}')
        if frac == 0 or frac == 1: problems.append(f'split {sp} has only one class')
    if a.check_files:
        miss = [p for p in used.clip_path if p and not os.path.exists(p)]
        if miss: problems.append(f'{len(miss)} clip files are missing')
    print('\n'.join(notes))
    print('PROBLEMS:' if problems else 'OK — no problems found'); [print(' -', p) for p in problems]
    sys.exit(1 if problems else 0)



# ---------------------------------------------------------------- grid (manual review)
def cmd_grid(a):
    import cv2
    m = pd.read_csv(a.manifest).fillna('')
    if 'path' not in m.columns and 'clip_path' in m.columns: m['path'] = m['clip_path']
    if a.label: m = m[m.label == a.label]
    if a.dataset: m = m[m.source_dataset == a.dataset]
    if a.split: m = m[m.split == a.split]
    if a.all:                                   # every clip, in file order, in pages of --n clips: out_1.jpg, out_2.jpg ...
        base, ext = os.path.splitext(a.out); m = m.reset_index(drop=True)
        for pg, k in enumerate(range(0, len(m), a.n), 1):
            part = argparse.Namespace(**{**vars(a), 'all': False, 'out': f'{base}_{pg}{ext}', 'seed': 0, 'n': a.n, 'split': ''})
            sub = m.iloc[k:k + a.n]; tmp = os.path.splitext(a.out)[0] + f'_page{pg}_input.csv'; sub.to_csv(tmp, index=False)
            part.manifest = tmp; part.no_offset = k
            cmd_grid(part); os.remove(tmp)
        return
    pick = m.sample(min(a.n, len(m)), random_state=a.seed).reset_index(drop=True) if a.n < len(m) else m.reset_index(drop=True)
    tiles, rows = [], []
    for i, r in pick.iterrows():
        cap = cv2.VideoCapture(r['path']); n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, n // 2)); ok, fr = cap.read(); cap.release()
        fr = cv2.resize(fr, (256, 144)) if ok else np.zeros((144, 256, 3), np.uint8)
        cv2.rectangle(fr, (0, 0), (46, 24), (0, 0, 0), -1); cv2.putText(fr, str(i + 1 + getattr(a, 'no_offset', 0)), (4, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
        tiles.append(fr); rows.append(dict(no=i + 1 + getattr(a, 'no_offset', 0), source_video=r['source_video'], path=r['path'],
                                          negative_subtype='', num_people='', night='', note=''))
    while len(tiles) % a.cols: tiles.append(np.zeros_like(tiles[0]))
    grid = np.vstack([np.hstack(tiles[k:k + a.cols]) for k in range(0, len(tiles), a.cols)])
    cv2.imwrite(a.out, grid)
    sheet = os.path.splitext(a.out)[0] + '_review.csv'
    pd.DataFrame(rows).to_csv(sheet, index=False)
    print(f'{len(pick)} clips -> {a.out}\nfill the review sheet: {sheet}  (negative_subtype from F1.1 tags, num_people 1-2/3-5/6+, night yes/no)')


# ---------------------------------------------------------------- tag
def cmd_tag(a):
    """negative_subtype only applies to non_fight clips (it says what kind of non-fight it is, for the false-alarm breakdown).
    Fight rows are always left empty. Rows come from the review sheets (matched on source_video); the rest of the non_fight
    clips in --splits get --default, so the reviewer only has to change the exceptions."""
    df = pd.read_csv(a.clips).fillna('')
    tags = {}
    for f in a.review:
        rv = pd.read_csv(f).fillna('')
        for _, r in rv.iterrows():
            t = str(r['negative_subtype']).strip()
            if t: tags[r['source_video']] = t
    bad = {t for t in tags.values() if t not in SUBTYPES}
    if bad: sys.exit(f'unknown subtype(s) {sorted(bad)}; allowed: {sorted(x for x in SUBTYPES if x)}')
    nf = df.label == 'non_fight'
    df.loc[~nf, 'negative_subtype'] = ''
    df.loc[nf & df.source_video.isin(tags), 'negative_subtype'] = df.loc[nf & df.source_video.isin(tags), 'source_video'].map(tags)
    if a.default:
        if a.default not in SUBTYPES: sys.exit(f'unknown default {a.default}')
        todo = nf & df.split.isin(a.splits) & (df.negative_subtype == '')
        df.loc[todo, 'negative_subtype'] = a.default
        print(f'{int(todo.sum())} non_fight clips in {a.splits} got the default tag "{a.default}"')
    df.to_csv(a.clips, index=False)
    base = os.path.splitext(a.clips)[0]
    for sp in ('train', 'val', 'test'):
        df[df.split == sp].to_csv(f'{base}_{sp}.csv', index=False)
    print(df[nf].groupby(['split', 'negative_subtype']).size().rename('clips').to_string())


# ---------------------------------------------------------------- report
def cmd_report(a):
    lines = ['# Inspection and preparation results (auto-generated by fight_data.py report)', '']
    rep = os.path.join(a.inspect_dir, 'dataset_report.json') if a.inspect_dir else ''
    if rep and os.path.exists(rep):
        r = json.load(open(rep))
        lines += ['## Inspection', '', f'- Videos: **{r["videos"]}**, unreadable: **{r["unreadable"]}**']
        for row in r.get('by_dataset_label', []):
            lines.append(f'- {row["source_dataset"]} / {row["label"] or "unlabeled"}: {row["n"]}')
        if 'duration_s' in r:
            d = r['duration_s']; lines.append(f'- Duration (s): min {d["min"]}, median {d["50%"]}, max {d["max"]}')
            lines.append(f'- FPS values: {r["fps_values"]}'); lines.append(f'- Top resolutions: {r["top_resolutions"]}')
            lines.append(f'- Clips shorter than 2 s: {r["short_clips_lt_2s"]}; height under 240 px: {r["low_res_height_lt_240"]}')
        lines.append('')
    if a.clips and os.path.exists(a.clips):
        c = pd.read_csv(a.clips).fillna('')
        lines += ['## Clips and split', '', '| split | label | clips | source videos |', '|---|---|---|---|']
        for (sp, lab), g in c.groupby(['split', 'label']):
            lines.append(f'| {sp} | {lab} | {len(g)} | {with_group(g).grp.nunique()} |')
        lines.append('')
    if a.review and os.path.exists(a.review):
        v = pd.read_csv(a.review).fillna(''); n = len(v)
        lines += [f'## Manual review ({n} clips)', '']
        for col in ('negative_subtype', 'num_people', 'night'):
            vc = v[col].astype(str).replace('', 'not filled').value_counts()
            lines.append(f'- {col}: ' + ', '.join(f'{k} = {x}' for k, x in vc.items()))
    open(a.out, 'w').write('\n'.join(lines) + '\n'); print('\n'.join(lines))



# ---------------------------------------------------------------- review-summary
def cmd_review_summary(a):
    """Summarize the hand-filled review_sample.csv (negative_subtype, num_people 1-2/3-5/6+, night yes/no)."""
    r = pd.read_csv(a.review).fillna('')
    done = r[(r.num_people != '') | (r.night != '') | (r.negative_subtype != '')]
    print(f'reviewed rows: {len(done)} of {len(r)}')
    if not len(done):
        print('Nothing filled in yet: open the CSV and fill negative_subtype (non_fight rows), num_people (1-2 / 3-5 / 6+), night (yes/no).'); return
    nf = done[done.label == 'non_fight']
    print('\nNon-fight clips by subtype (hard negatives):'); print(nf.negative_subtype.replace('', 'unfilled').value_counts().to_string())
    print('\nPeople visible:'); print(done.num_people.replace('', 'unfilled').value_counts().to_string())
    print('\nNight / low light:'); print(done.night.replace('', 'unfilled').str.lower().value_counts().to_string())
    bad = set(done.negative_subtype) - SUBTYPES
    if bad: print('\nWARNING unknown subtype values:', bad)


# ---------------------------------------------------------------- intervals
def cmd_intervals(a):
    """Merge an annotation CSV into the manifest.  Annotation columns: video, start_s, end_s
    (video = file name with or without extension, or the full source_video id).  Several rows per video are allowed."""
    m = pd.read_csv(a.manifest).fillna('')
    ann = pd.read_csv(a.annotations)
    ann['key'] = ann['video'].astype(str).map(lambda v: os.path.splitext(os.path.basename(v))[0])
    stem = m.path.map(lambda v: os.path.splitext(os.path.basename(v))[0])
    found = set()
    for key, g in ann.groupby('key'):
        idx = m.index[(stem == key) | (m.source_video == key)]
        if len(idx) == 0: continue
        iv = ';'.join(f'{x.start_s:g}-{x.end_s:g}' for x in g.sort_values('start_s').itertuples())
        m.loc[idx, 'fight_intervals'] = iv; found.add(key)
    miss = sorted(set(ann.key) - found)
    m.to_csv(a.out, index=False)
    print(f'{len(found)} videos got intervals; {len(miss)} annotation names matched no video' + (f': {miss[:10]}' if miss else ''))
    print(f'{int((m.fight_intervals != "").sum())} of {len(m)} manifest videos now have intervals')

# ---------------------------------------------------------------- main
def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest='cmd', required=True)
    x = s.add_parser('manifest'); x.add_argument('--root', required=True); x.add_argument('--dataset', required=True)
    x.add_argument('--kind', choices=['clip', 'long'], default='clip'); x.add_argument('--view', default='other')
    x.add_argument('--license-ok', default='unknown'); x.add_argument('--group-regex', default='', help="regex removed from the file name to get the ORIGINAL video id, e.g. '_\\d+$' for RWF-2000 (clips cut from the same YouTube video share a group)"); x.add_argument('--out', default='manifest.csv'); x.set_defaults(f=cmd_manifest)
    x = s.add_parser('inspect'); x.add_argument('--manifest', required=True); x.add_argument('--out', default='inspect_out')
    x.add_argument('--samples', type=int, default=12); x.add_argument('--review-n', type=int, default=50); x.set_defaults(f=cmd_inspect)
    x = s.add_parser('review-summary'); x.add_argument('--review', required=True); x.set_defaults(f=cmd_review_summary)
    x = s.add_parser('intervals'); x.add_argument('--manifest', required=True); x.add_argument('--annotations', required=True)
    x.add_argument('--out', default='manifest_with_intervals.csv'); x.set_defaults(f=cmd_intervals)
    x = s.add_parser('cut'); x.add_argument('--manifest', required=True); x.add_argument('--out', default='clips.csv')
    x.add_argument('--window', type=float, default=5.0); x.add_argument('--stride', type=float, default=5.0)
    x.add_argument('--max-neg-per-video', type=int, default=0); x.add_argument('--seed', type=int, default=0)
    x.add_argument('--write', action='store_true', help='also cut the clip files with ffmpeg'); x.add_argument('--clips-dir', default='clips')
    x.set_defaults(f=cmd_cut)
    x = s.add_parser('split'); x.add_argument('--clips', required=True); x.add_argument('--out', default='clips_split.csv')
    x.add_argument('--ratios', type=float, nargs=3, default=[0.7, 0.15, 0.15]); x.add_argument('--seed', type=int, default=0)
    x.add_argument('--holdout-dataset', default=''); x.add_argument('--use-official', action='store_true')
    x.add_argument('--map-official', default='', help='rename official splits, e.g. test=val'); x.set_defaults(f=cmd_split)
    x = s.add_parser('validate'); x.add_argument('--clips', required=True); x.add_argument('--check-files', action='store_true')
    x.add_argument('--allow-empty', nargs='*', default=[], help='splits allowed to be empty, e.g. test'); x.set_defaults(f=cmd_validate)
    x = s.add_parser('grid'); x.add_argument('--manifest', required=True); x.add_argument('--out', default='review_grid.jpg')
    x.add_argument('--label', default='non_fight'); x.add_argument('--dataset', default=''); x.add_argument('--n', type=int, default=50)
    x.add_argument('--cols', type=int, default=5); x.add_argument('--seed', type=int, default=0)
    x.add_argument('--split', default='', help='with a clips csv: only this split'); x.add_argument('--all', action='store_true', help='every clip, in pages of --n'); x.set_defaults(f=cmd_grid)
    x = s.add_parser('tag', help='write negative_subtype from review sheets into the split csvs'); x.add_argument('--clips', required=True)
    x.add_argument('--review', nargs='*', default=[]); x.add_argument('--default', default='', help='tag for non_fight clips of --splits that no review sheet mentions (e.g. normal)')
    x.add_argument('--splits', nargs='*', default=['val']); x.set_defaults(f=cmd_tag)
    x = s.add_parser('report'); x.add_argument('--inspect-dir', default=''); x.add_argument('--clips', default=''); x.add_argument('--review', default='')
    x.add_argument('--out', default='inspection_results.md'); x.set_defaults(f=cmd_report)
    a = p.parse_args(); a.f(a)

if __name__ == '__main__':
    main()
