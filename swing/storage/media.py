"""Files on disk for each recording: the upload, the playable video, the pose track.

Layout:  <root>/recordings/<id>/{original.<ext>, video.mp4, pose.npz}
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path
from typing import BinaryIO

import numpy as np

from swing.domain.pose import FrameSize, PoseTrack

ALLOWED_VIDEO_SUFFIXES = frozenset({".mov", ".mp4", ".m4v", ".avi", ".mkv", ".webm"})
MAX_UPLOAD_BYTES = 2 * 1024**3
_CHUNK = 1 << 20


class UploadRejected(Exception):
    """The upload isn't acceptable (type or size). Message is user-facing."""


class MediaStore:
    def __init__(self, root: Path) -> None:
        self._root = root

    def recording_dir(self, recording_id: int) -> Path:
        return self._root / "recordings" / str(int(recording_id))

    def video_path(self, recording_id: int) -> Path:
        return self.recording_dir(recording_id) / "video.mp4"

    def pose_path(self, recording_id: int) -> Path:
        return self.recording_dir(recording_id) / "pose.npz"

    def upload_path(self, recording_id: int) -> Path:
        """The stored original upload. Raises FileNotFoundError if missing."""
        for path in sorted(self.recording_dir(recording_id).glob("original.*")):
            return path
        raise FileNotFoundError(f"no upload stored for recording {recording_id}")

    @staticmethod
    def check_upload_name(original_name: str) -> str:
        """The file suffix to store under. Raises UploadRejected for non-video files."""
        suffix = Path(original_name).suffix.lower()
        if suffix not in ALLOWED_VIDEO_SUFFIXES:
            allowed = ", ".join(sorted(ALLOWED_VIDEO_SUFFIXES))
            raise UploadRejected(f"unsupported file type {suffix or '(none)'}; use one of {allowed}")
        return suffix

    def save_upload(self, recording_id: int, source: BinaryIO, original_name: str,
                    max_bytes: int = MAX_UPLOAD_BYTES) -> Path:
        """Stream an upload to disk. The stored name never uses the client's filename.

        Raises:
            UploadRejected: wrong type, or larger than max_bytes.
        """
        suffix = self.check_upload_name(original_name)
        destination = self.recording_dir(recording_id) / f"original{suffix}"
        written = 0
        with self._atomic_file(destination) as out:
            while chunk := source.read(_CHUNK):
                written += len(chunk)
                if written > max_bytes:
                    raise UploadRejected(f"file is larger than {max_bytes // 1024**2} MB")
                out.write(chunk)
        if written == 0:
            destination.unlink(missing_ok=True)
            raise UploadRejected("the file is empty")
        return destination

    def save_track(self, recording_id: int, track: PoseTrack) -> None:
        with self._atomic_file(self.pose_path(recording_id)) as out:
            np.savez_compressed(
                out,
                xy=track.positions,
                visibility=track.visibilities,
                fps=np.float64(track.fps),
                size=np.array([track.frame_size.width, track.frame_size.height]),
            )

    def load_track(self, recording_id: int) -> PoseTrack:
        """Raises FileNotFoundError if the recording hasn't been analyzed."""
        with np.load(self.pose_path(recording_id)) as data:
            width, height = (int(v) for v in data["size"])
            return PoseTrack(data["xy"], data["visibility"], float(data["fps"]), FrameSize(width, height))

    def delete(self, recording_id: int) -> None:
        shutil.rmtree(self.recording_dir(recording_id), ignore_errors=True)

    class _atomic_file:
        """Write to a temp file in the same directory, fsync, then rename into place."""

        def __init__(self, destination: Path) -> None:
            self._destination = destination

        def __enter__(self) -> BinaryIO:
            self._destination.parent.mkdir(parents=True, exist_ok=True)
            fd, name = tempfile.mkstemp(dir=self._destination.parent, prefix=".partial-")
            self._temp = Path(name)
            self._file = os.fdopen(fd, "wb")
            return self._file

        def __exit__(self, exc_type, exc, tb) -> None:
            try:
                if exc_type is None:
                    self._file.flush()
                    os.fsync(self._file.fileno())
            finally:
                self._file.close()
            if exc_type is None:
                os.replace(self._temp, self._destination)
            else:
                self._temp.unlink(missing_ok=True)
