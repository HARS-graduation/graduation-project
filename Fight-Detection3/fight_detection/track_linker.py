from collections import deque
from datetime import datetime, timedelta
from uuid import uuid5, NAMESPACE_URL


def evidence_for_group(group, frames, score, start_s, end_s):
    ids = set(int(i) for i in group.track_ids)
    if len(ids) < 2 or not frames:
        return None
    frame = max(frames, key=lambda f: (sum(t.track_id in ids for t in f.tracks), f.frame_id))
    boxes = []
    for t in frame.tracks:
        if t.track_id in ids:
            x1, y1, x2, y2 = map(float, t.box)
            if 0 <= x1 < x2 <= frame.width and 0 <= y1 < y2 <= frame.height:
                boxes.append(dict(track_id=int(t.track_id), x1=x1, y1=y1, x2=x2, y2=y2, confidence=float(t.confidence)))
    if len(boxes) < 2:
        return None
    return dict(track_ids=sorted(b['track_id'] for b in boxes), bounding_boxes=boxes, frame_id=int(frame.frame_id), roi_score=float(score), start_s=float(start_s), end_s=float(end_s))


def best_evidence(items):
    return max((e for e in items if e is not None), key=lambda e: (e['roi_score'], len(e['bounding_boxes']), e['end_s']), default=None)


class FightTrackLinker:
    def __init__(self, logic, formatter, camera_id, video_key, anchor, fps, source_offset_s=0):
        self.logic = logic
        self.formatter = formatter
        self.camera_id = camera_id
        self.video_key = video_key
        self.anchor = anchor
        self.fps = fps
        self.source_offset_s = source_offset_s
        self.recent = deque(maxlen=5)
        self.times = {}
        self.events = []
        self.current = None

    def iso(self, t):
        return (self.anchor + timedelta(seconds=self.source_offset_s + t)).isoformat()

    def update(self, tick, end_s, score, evidence):
        self.times[tick] = float(end_s)
        if score < self.logic.threshold:
            evidence = None
        self.recent.append(evidence)
        transition = self.logic.update(tick, score)
        if transition and transition['event'] == 'alert_started':
            self.current = dict(start_s=float(end_s), evidence=best_evidence(self.recent))
        elif self.current is not None:
            self.current['evidence'] = best_evidence([self.current['evidence'], evidence])
        if transition and transition['event'] == 'alert_ended':
            self.emit(transition['peak_score'], float(end_s))

    def emit(self, peak, end_s):
        start = self.current['start_s']
        e = self.current['evidence']
        ids = e['track_ids'] if e else []
        boxes = e['bounding_boxes'] if e else []
        metadata = dict(model_name='r2plus1d_18', fps=float(self.fps), threshold=0.70, source_video=self.video_key, source_offset_sec=self.source_offset_s, alert_start_sec=self.source_offset_s+start, alert_end_sec=None if end_s is None else self.source_offset_s+end_s, timestamp_basis='simulated_replay', severity_policy='demo_constant_medium', attribution='roi_candidates_unverified' if e else 'unlinked', roi_score=e['roi_score'] if e else None, roi_window_sec=[self.source_offset_s+e['start_s'], self.source_offset_s+e['end_s']] if e else None, evidence_frame_id=e['frame_id'] if e else None, frame_id_basis='demo_clip', override_enabled=False)
        if end_s is not None:
            metadata['duration_sec'] = end_s-start
        event = self.formatter.format_event(event_id=str(uuid5(NAMESPACE_URL, f'{self.camera_id}:{self.video_key}:{self.source_offset_s}:{self.anchor.isoformat()}:{start}')), camera_id=self.camera_id, timestamp=self.iso(start), start_time=self.iso(start), end_time=None if end_s is None else self.iso(end_s), confidence=float(peak), severity='medium', status='active', frame_id=e['frame_id'] if e else None, involved_track_ids=ids, bounding_boxes=boxes, metadata=metadata)
        assert set(b['track_id'] for b in boxes).issubset(ids)
        self.events.append(event)
        self.current = None

    def finish(self):
        if self.current is not None:
            self.emit(self.logic.active['peak_score'], None)
        return self.events
