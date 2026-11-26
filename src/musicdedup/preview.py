"""Bounded, on-demand PCM previews for DSD files that browsers cannot decode."""

from __future__ import annotations

import contextlib
import os
import subprocess
import tempfile
import threading

from .executor import _matches

_MAX_BYTES = 400 * 1024 * 1024
_SLOT = threading.BoundedSemaphore(1)


class PreviewError(Exception):
    pass


@contextlib.contextmanager
def audio_preview(track: dict, state_dir: str):
    """Yield a temporary 44.1 kHz stereo PCM WAV. Originals are read-only.

    Temporary output uses the persistent data volume, avoiding a small /tmp tmpfs.
    Only one preview is generated/served at a time to bound decoder resources.
    """
    if not _SLOT.acquire(timeout=130):
        raise PreviewError('Another audio preview is busy; try again shortly')
    try:
        if why := _matches(track):
            raise PreviewError(f'Track {why}; rescan before previewing')
        os.makedirs(state_dir, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='audio-preview-', dir=state_dir) as temporary:
            output = os.path.join(temporary, 'preview.wav')
            demuxer = 'dsf' if track['path'].lower().endswith('.dsf') else 'iff'
            try:
                result = subprocess.run(
                    ['ffmpeg', '-nostdin', '-v', 'error', '-threads', '1', '-protocol_whitelist', 'file',
                     '-f', demuxer, '-i', track['path'],
                     '-map', '0:a:0', '-vn', '-map_metadata', '-1', '-ac', '2', '-ar', '44100',
                     '-c:a', 'pcm_s16le', '-threads', '1', '-fs', str(_MAX_BYTES), output],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise PreviewError('Audio preview needs working FFmpeg and must finish within 120 seconds') from exc
            if result.returncode or not os.path.exists(output):
                raise PreviewError('FFmpeg could not decode this audio preview')
            if os.path.getsize(output) >= _MAX_BYTES:
                raise PreviewError('This track is too long for a browser preview')
            if why := _matches(track):
                raise PreviewError(f'Track {why}; rescan before previewing')
            yield output
    finally:
        _SLOT.release()
