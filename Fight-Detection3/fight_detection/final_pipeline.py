import csv
import json
import time
from pathlib import Path
from datetime import datetime, timezone
import cv2
import numpy as np
import torch
from person_detection.detector import DetectorConfig
from person_detection.tracking_pipeline import TrackingPipeline
from fight_model.model import load_checkpoint
from fight_model.config import ClipInputConfig
from fight_model.data import ClipLoader
from fight_model.video import iter_windows, probe
from fight_model.borders import detect_black_borders
from fight_model.transforms import resize_clip_short_side
from fight_model.roi import load_tracking_jsonl, frames_in_window, window_inputs
from .fight_event_formatter import FightEventFormatter
from .fight_alert_final import FinalFightAlertLogic
from .track_linker import FightTrackLinker, evidence_for_group, best_evidence


@torch.inference_mode()
def run_pipeline(video, model_path, detector_path, root, out, source_video=None, source_offset_s=0, camera_id='CAM-001', anchor=None):
    video, root, out = Path(video), Path(root), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    anchor = anchor or datetime(2000, 1, 1, tzinfo=timezone.utc)
    start_time = time.perf_counter()
    info = probe(str(video))
    assert info.fps_reported and abs(info.fps-round(info.fps)) < 1e-6, 'Demo requires integer FPS'
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    config = DetectorConfig(model=str(detector_path), conf=0.20, iou=0.50, imgsz=640, device='0' if device=='cuda' else 'cpu', min_box_height=0.0, classes=[0])
    tracks_path = out/'tracking.jsonl'
    tracking = TrackingPipeline(str(root/'botsort_noreid_90.yaml'), str(root/'tracking.schema.json'), config)
    n = 0
    track_ids = set()
    with (out/'tracking.part.jsonl').open('w') as f:
        from datetime import timedelta
        for payload in tracking.run(str(video), camera_id=camera_id, recording_start=anchor+timedelta(seconds=source_offset_s)):
            n += 1
            assert payload['frame_id'] == n
            track_ids.update(t['track_id'] for t in payload['tracks'])
            f.write(json.dumps(payload, allow_nan=False)+'\n')
            if n % 100 == 0:
                print('Tracked frames:', n, flush=True)
    assert n > 0 and n == info.frames_reported, "Tracking/video frame-count mismatch"
    (out/'tracking.part.jsonl').replace(tracks_path)
    del tracking
    if device=='cuda':
        torch.cuda.empty_cache()
    tracks = load_tracking_jsonl(str(tracks_path))
    assert [f.frame_id for f in tracks] == list(range(1, n+1))
    model, ck = load_checkpoint(str(model_path), map_location='cpu')
    model.to(device)
    assert abs(float(ck['threshold'])-0.70)<1e-6
    cfg_d = dict(ck['config'])
    for key in ('mean','std','jpeg_quality','contrast_range','gamma_range','standardize_gain'):
        if key in cfg_d:
            cfg_d[key] = tuple(cfg_d[key])
    cfg = ClipInputConfig(**cfg_d).with_overrides(eval_crops=ck.get('final_eval_crops',1))
    loader = ClipLoader(cfg)
    formatter = FightEventFormatter(str(root/'fight.schema.json'))
    linker = FightTrackLinker(FinalFightAlertLogic(camera_id, override_enabled=False), formatter, camera_id, source_video or video.name, anchor, info.fps, source_offset_s)
    border = detect_black_borders(str(video)) if cfg.crop_black_borders else None
    rows=[]
    tick=5
    for window in iter_windows(str(video), cfg.quality_short_side, 5, 1, keep_full=True):
        if abs(window.end_s-tick)>1e-6:
            continue
        frames=window.frames
        if border is not None:
            sx,sy=frames.shape[2]/info.width,frames.shape[1]/info.height
            x1,y1,x2,y2=(int(round(border[0]*sx)),int(round(border[1]*sy)),int(round(border[2]*sx)),int(round(border[3]*sy)))
            frames=resize_clip_short_side(np.ascontiguousarray(frames[:,y1:y2,x1:x2]),cfg.quality_short_side)
        x=torch.from_numpy(loader.frames_to_input(frames,train=False))[None].to(device)
        score=float(model.fight_score(x)[0])
        evidence=None
        group_count=0
        if score>=0.70:
            in_window=frames_in_window(tracks,window.start_s,window.end_s,info.fps)
            candidates=[]
            for g, inp in window_inputs(window,tracks,info.fps,loader,fallback='skip'):
                roi_score=float(model.fight_score(torch.from_numpy(inp)[None].to(device))[0])
                group_count+=1
                candidates.append(evidence_for_group(g,in_window,roi_score,window.start_s,window.end_s))
            evidence=best_evidence(candidates)
            if evidence is not None and evidence['roi_score']<0.70:
                evidence=None
        linker.update(tick,window.end_s,score,evidence)
        rows.append(dict(start_sec=window.start_s,end_sec=window.end_s,source_start_sec=source_offset_s+window.start_s,source_end_sec=source_offset_s+window.end_s,score=score,roi_groups=group_count,roi_score=evidence['roi_score'] if evidence else None,track_ids=' '.join(map(str,evidence['track_ids'])) if evidence else ''))
        print('Window',tick,'score',round(score,3),'candidate IDs',rows[-1]['track_ids'],flush=True)
        tick+=1
    assert rows, 'No complete model windows'
    assert len(rows) == max(0, (n - round(5*info.fps)) // round(info.fps) + 1), 'Incomplete regular windows'
    events=linker.finish()
    for event in events:
        formatter.validator.validate(event)
        assert set(event['involved_track_ids']).issubset(track_ids)
    with (out/'fight_scores.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (out/'fight_events.json').write_text(json.dumps(events,indent=2,allow_nan=False))
    (out/'fight_events.jsonl').write_text(''.join(json.dumps(e,allow_nan=False)+'\n' for e in events))
    report=dict(video=source_video or video.name,source_offset_s=source_offset_s,device=device,tracking_frames=n,unique_track_ids=len(track_ids),windows=len(rows),positive_windows=sum(r['score']>=0.70 for r in rows),events=len(events),linked_events=sum(bool(e['involved_track_ids']) for e in events),unlinked_events=sum(not e['involved_track_ids'] for e in events),all_events_schema_valid=True,processing_seconds=round(time.perf_counter()-start_time,2),scope='recorded_video_smoke_test',roi_threshold_provisional=True)
    (out/'pipeline_summary.json').write_text(json.dumps(report,indent=2))
    return report,events
