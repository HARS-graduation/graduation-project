"""Video input and frame preprocessing (Task 2.2).

One entry point, ``VideoSource``, for the two inputs in the HORUS/HARS
architecture:
- a recorded video file (replay, evaluation, demos), and
- a live stream (RTSP from MediaMTX, or a webcam index).

Design decisions and why:

1. **Files are read sequentially and never drop frames.** Evaluation against
   the ground truth needs frame N of our output to be frame N of ``gt.txt``.
   Frame ids start at 1 to match the MOT files.

2. **Live streams use a "latest frame" reader thread.** If inference is slower
   than the camera FPS, a plain ``cap.read()`` loop falls further and further
   behind real time (OpenCV buffers frames). For surveillance, an old frame is
   worse than a skipped one, so a background thread keeps only the newest
   frame. Frame ids then follow the *camera's* frame counter, so gaps show
   which frames were skipped.

3. **No resizing here by default.** The detector letterboxes internally to
   its own input size and returns boxes in original-frame pixels. Resizing
   here as well would cost detail (small, far-away people) and would force
   every consumer to rescale boxes. ``max_width`` exists only for very large
   streams (e.g. 4K) where decoding cost matters; the scale factor is kept so
   boxes can be mapped back.

4. **Timestamps.** For files: position in the video (frame_index / fps), which
   is deterministic. For live streams: also the UTC wall-clock time, which is
   what the backend (Task 4.3) needs to align cameras.

5. **Sampling (``frame_stride``).** Process every k-th frame to save compute.
   Default 1 (every frame), because trackers degrade when the gap between
   frames grows (larger motion -> worse Kalman prediction and IoU matching).
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterator, Optional, Union

import cv2
import numpy as np


@dataclass
class Frame:
    camera_id: str
    frame_id: int  # 1-based, in the source's own numbering
    timestamp_ms: float
    image: np.ndarray  # BGR, possibly downscaled (see ``scale``)
    scale: float = 1.0  # image_size / original_size; 1.0 means not resized
    wallclock_utc: Optional[str] = None

    @property
    def height(self) -> int:
        return self.image.shape[0]

    @property
    def width(self) -> int:
        return self.image.shape[1]


def _is_live(source: Union[str, int]) -> bool:
    if isinstance(source, int):
        return True
    s = str(source).lower()
    return s.isdigit() or s.startswith(("rtsp://", "rtmp://", "http://", "https://", "udp://", "tcp://"))


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class VideoSource:
    """Iterate over preprocessed frames of a file or a live stream.

    Example::

        with VideoSource("palace.mp4", camera_id="cam-01") as src:
            for frame in src:
                ...
    """

    def __init__(
        self,
        source: Union[str, int],
        camera_id: str = "cam-01",
        frame_stride: int = 1,
        max_width: Optional[int] = None,
        max_frames: Optional[int] = None,
        reconnect_attempts: int = 5,
        reconnect_delay_s: float = 2.0,
    ):
        if frame_stride < 1:
            raise ValueError("frame_stride must be >= 1")
        self.source = int(source) if isinstance(source, str) and source.isdigit() else source
        self.camera_id = camera_id
        self.frame_stride = frame_stride
        self.max_width = max_width
        self.max_frames = max_frames
        self.reconnect_attempts = reconnect_attempts
        self.reconnect_delay_s = reconnect_delay_s
        self.is_live = _is_live(self.source)

        self._cap: Optional[cv2.VideoCapture] = None
        self._open()
        self.fps = self._cap.get(cv2.CAP_PROP_FPS) or 0.0
        if self.fps <= 0 or self.fps > 240:  # some streams report 0 or garbage
            self.fps = 25.0
        self.width = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        n = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self.frame_count = n if (n > 0 and not self.is_live) else None

        # live-stream reader state
        self._lock = threading.Lock()
        self._latest: Optional[tuple] = None  # (frame_id, image, wallclock)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.dropped_frames = 0
        self.read_errors = 0

    # ------------------------------------------------------------------ open
    def _open(self) -> None:
        if self._cap is not None:
            self._cap.release()
        self._cap = cv2.VideoCapture(self.source)
        if self.is_live:
            self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if not self._cap.isOpened():
            raise IOError(f"Cannot open video source: {self.source!r}")

    def info(self) -> dict:
        return {
            "source": str(self.source), "camera_id": self.camera_id, "live": self.is_live,
            "fps": self.fps, "width": self.width, "height": self.height,
            "frame_count": self.frame_count, "frame_stride": self.frame_stride,
        }

    # ----------------------------------------------------------- preprocess
    def _preprocess(self, image: np.ndarray) -> tuple:
        """Validate and optionally downscale one decoded frame."""
        if image is None or image.size == 0:
            raise ValueError("empty frame")
        if image.ndim == 2:  # grayscale camera -> 3 channels, the detector expects BGR
            image = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        scale = 1.0
        if self.max_width and image.shape[1] > self.max_width:
            scale = self.max_width / image.shape[1]
            image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        return image, scale

    # ---------------------------------------------------------------- files
    def _iter_file(self) -> Iterator[Frame]:
        frame_id = 0
        emitted = 0
        while True:
            ok, image = self._cap.read()
            if not ok:
                break
            frame_id += 1
            if (frame_id - 1) % self.frame_stride:
                continue
            try:
                image, scale = self._preprocess(image)
            except ValueError:
                self.read_errors += 1
                continue
            # (frame_id - 1) / fps is exact and reproducible, unlike CAP_PROP_POS_MSEC
            ts = (frame_id - 1) * 1000.0 / self.fps
            yield Frame(self.camera_id, frame_id, ts, image, scale)
            emitted += 1
            if self.max_frames and emitted >= self.max_frames:
                break

    # ----------------------------------------------------------------- live
    def _reader(self) -> None:
        frame_id = 0
        failures = 0
        while not self._stop.is_set():
            ok, image = self._cap.read()
            if not ok:
                failures += 1
                self.read_errors += 1
                if failures > self.reconnect_attempts:
                    self._stop.set()
                    break
                time.sleep(self.reconnect_delay_s)
                try:
                    self._open()
                except IOError:
                    pass
                continue
            failures = 0
            frame_id += 1
            with self._lock:
                if self._latest is not None:
                    self.dropped_frames += 1  # previous frame was never consumed
                self._latest = (frame_id, image, _utc_now())

    def _iter_live(self) -> Iterator[Frame]:
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()
        start = time.monotonic()
        emitted = 0
        while not self._stop.is_set() or self._latest is not None:
            with self._lock:
                item, self._latest = self._latest, None
            if item is None:
                time.sleep(0.002)
                continue
            frame_id, image, wall = item
            if (frame_id - 1) % self.frame_stride:
                continue
            try:
                image, scale = self._preprocess(image)
            except ValueError:
                self.read_errors += 1
                continue
            ts = (time.monotonic() - start) * 1000.0
            yield Frame(self.camera_id, frame_id, ts, image, scale, wall)
            emitted += 1
            if self.max_frames and emitted >= self.max_frames:
                break

    # ------------------------------------------------------------ protocol
    def __iter__(self) -> Iterator[Frame]:
        return self._iter_live() if self.is_live else self._iter_file()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        if self._cap is not None:
            self._cap.release()

    def __enter__(self) -> "VideoSource":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
