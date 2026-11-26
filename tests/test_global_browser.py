"""Optional browser regression. Set MUSICDEDUP_BROWSER to a Chromium executable."""

import os
import threading

import pytest
from test_integration import FLAC, MP3, melody, write_audio

from musicdedup.planner import Options
from musicdedup.web.access import AccessPolicy
from musicdedup.web.server import App, make_server

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not os.getenv('MUSICDEDUP_BROWSER'), reason='set MUSICDEDUP_BROWSER')]


def test_track_review_in_browser(tmp_path):
    playwright = pytest.importorskip('playwright.sync_api')
    root = tmp_path / 'library'
    for i, label in enumerate(('Study', 'Ballad')):
        samples = melody(i)
        tags = ['-metadata', 'artist=Sample Trio', '-metadata', f'title={label}']
        write_audio(str(root / 'Collection' / f'{label}.flac'), samples, FLAC + tags)
        write_audio(str(root / 'Singles' / f'copy-{i}.mp3'), samples, MP3 + tags)
    app = App(str(tmp_path / 'plan.json'), AccessPolicy(), state_dir=str(tmp_path / 'state'),
              cache_path=str(tmp_path / 'fp.db'), move_to=str(tmp_path / 'quarantine'), allow_delete=False,
              library=[str(root)], scan_options=Options(), workers=2)
    server = make_server(app, '127.0.0.1', 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with playwright.sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ['MUSICDEDUP_BROWSER'])
            page = browser.new_page(viewport={'width': 375, 'height': 760})
            errors = []
            page.on('pageerror', lambda exc: errors.append(str(exc)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.get_by_role('link', name='Global Tracks').click()
            page.get_by_role('button', name='Scan global tracks').click()
            page.get_by_text('Fingerprint matches', exact=True).wait_for(timeout=30000)
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), page.evaluate(
                "Array.from(document.querySelectorAll('*')).filter(e=>e.getBoundingClientRect().right>innerWidth)"
                ".slice(0,16).map(e=>[e.tagName,e.className,e.getBoundingClientRect().right])")
            page.get_by_label('Filter', exact=True).select_option('Cross-format')
            page.get_by_label('Search tracks').fill('Study')
            page.get_by_role('button', name='A/B compare').click()
            page.get_by_role('dialog').wait_for()
            page.get_by_text('Same audio', exact=True).first.wait_for()
            dialog = page.get_by_role('dialog')
            dialog.locator('.lane.a svg path').wait_for()
            dialog.locator('.lane.b svg path').wait_for()
            dialog.get_by_role('button', name='Play', exact=True).click()
            pause = dialog.get_by_role('button', name='Pause', exact=True)
            pause.wait_for()
            copy_b = dialog.get_by_role('radiogroup', name='Which copy you hear').get_by_role('radio').nth(1)
            copy_b.click()
            assert copy_b.is_checked()
            pause.click()
            page.go_back()
            page.get_by_role('button', name='Keep this instead').click()
            page.get_by_text('Accepted ·', exact=False).first.wait_for()
            page.get_by_role('button', name='Undo decision').click()
            page.get_by_role('button', name='Keep all', exact=True).click()
            page.get_by_label('Filter', exact=True).select_option('Skipped')
            page.get_by_text('Kept all ·', exact=False).first.wait_for()
            page.get_by_label('Filter', exact=True).select_option('All')
            page.get_by_label('Search tracks').fill('')
            page.get_by_role('button', name='English / 简体中文').click()
            page.reload()
            page.get_by_role('heading', name='全局单曲去重').wait_for()
            assert page.locator('html').get_attribute('lang') == 'zh-CN'
            page.get_by_label('筛选', exact=True).select_option('Skipped')
            page.get_by_text('已全部保留 ·', exact=False).first.wait_for()
            page.get_by_label('筛选', exact=True).select_option('All')
            page.get_by_text('批量审核', exact=True).click()
            page.get_by_role('button', name='确认这 1 组（共 1 个文件）').click()
            page.get_by_role('link', name='已确认 1 组 · 待移动 1 个文件', exact=False).click()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            page.get_by_role('button', name='English / 简体中文').click()
            page.get_by_role('button', name='Dry run').click()
            page.get_by_text('Simulation complete · 1 file would move').wait_for()
            assert len(list(root.rglob('*.mp3'))) == 2
            page.get_by_label('I accept that these albums').check()
            page.get_by_role('button', name='Move to quarantine').click()
            page.get_by_text('Move · 1 moved', exact=True).wait_for()
            page.get_by_role('link', name='History').click()
            page.get_by_role('button', name='Undo this').click()
            page.get_by_text('Undone', exact=True).wait_for()
            assert len(list(root.rglob('*.mp3'))) == 2
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
