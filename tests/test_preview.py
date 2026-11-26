"""Real DSD decoding into a browser-compatible preview using generated samples."""
import json
import os
import shutil
import struct
import threading
import wave
from pathlib import Path

import pytest
from test_web import call

from musicdedup.planner import PLAN_FORMAT, PLAN_VERSION
from musicdedup.preview import PreviewError, audio_preview
from musicdedup.web.access import AccessPolicy
from musicdedup.web.server import App, make_server

pytestmark = pytest.mark.skipif(not shutil.which('ffmpeg'), reason='needs ffmpeg')


@pytest.fixture
def dsd(tmp_path):
    path = tmp_path / 'sample.dsf'
    # One stereo DSD64 block per channel, with a deterministic bit pattern.
    payload = bytes([0x69, 0x96]) * 4096
    fmt = struct.pack('<4sQIIIIIIQII', b'fmt ', 52, 1, 0, 2, 2, 2822400, 1, 32768, 4096, 0)
    data = struct.pack('<4sQ', b'data', len(payload) + 12) + payload
    path.write_bytes(struct.pack('<4sQQQ', b'DSD ', 28, 28 + len(fmt) + len(data), 0) + fmt + data)
    stat = path.stat()
    return {'path': str(path), 'size': stat.st_size, 'mtime_ns': stat.st_mtime_ns}


def test_dsd_preview_cleanup_and_stale_file(dsd, tmp_path):
    original = Path(dsd['path']).read_bytes()
    state = str(tmp_path / 'state')
    with audio_preview(dsd, state) as output:
        with wave.open(output) as wav:
            assert (wav.getnchannels(), wav.getframerate(), wav.getsampwidth()) == (2, 44100, 2)
            assert wav.getnframes() > 0
    assert not Path(output).exists()
    assert list(Path(state).iterdir()) == []
    assert Path(dsd['path']).read_bytes() == original
    Path(dsd['path']).write_bytes(b'changed')
    with pytest.raises(PreviewError, match='changed'):
        with audio_preview(dsd, state):
            pytest.fail('stale track accepted')


def test_preview_failure_cleanup(dsd, tmp_path):
    path = Path(dsd['path'])
    path.write_bytes(b'not an audio file')
    dsd.update(size=path.stat().st_size, mtime_ns=path.stat().st_mtime_ns)
    state = tmp_path / 'state'
    with pytest.raises(PreviewError, match='could not decode'):
        with audio_preview(dsd, str(state)):
            pytest.fail('invalid audio accepted')
    assert list(state.iterdir()) == []


def test_dsd_http_and_browser(dsd, tmp_path):
    plan = {'format': PLAN_FORMAT, 'version': PLAN_VERSION, 'created': 'fixture', 'groups': [],
            'folders': {str(tmp_path): {'tracks': [dsd]}}, 'roots': [str(tmp_path)]}
    path = tmp_path / 'plan.json'
    path.write_text(json.dumps(plan))
    app = App(str(path), AccessPolicy(), state_dir=str(tmp_path / 'state'), cache_path=None,
              move_to=None, allow_delete=False)
    server = make_server(app, '127.0.0.1', 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        from urllib.parse import urlencode
        base = f'http://127.0.0.1:{server.server_port}'
        url = '/api/audio?' + urlencode({'path': dsd['path']})
        status, data = call(base, url)
        assert status == 200 and data[:4] == b'RIFF' and data[8:12] == b'WAVE'
        status, chunk = call(base, url, headers={'Range': 'bytes=0-11'})
        assert status == 206 and chunk == data[:12]
        assert call(base, '/api/audio?path=/unknown.dsf')[0] == 404
        if os.getenv('MUSICDEDUP_BROWSER'):
            from playwright.sync_api import sync_playwright
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ['MUSICDEDUP_BROWSER'])
                page = browser.new_page()
                page.goto(base + '/api/session')
                decoded = page.evaluate('''async url => {
                    const ctx = new AudioContext();
                    const response = await fetch(url);
                    const buffer = await ctx.decodeAudioData(await response.arrayBuffer());
                    await ctx.close();
                    return buffer.duration;
                }''', url)
                assert decoded > 0
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
