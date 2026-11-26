import json
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import FLAC16, MP3_320, make_fp
from test_web import call, wait_job

from musicdedup.cache import Cache
from musicdedup.decisions import DecisionError
from musicdedup.executor import PlanError, apply_plan, undo
from musicdedup.fingerprint import Comparison
from musicdedup.global_tracks import build_tracks, track_removals
from musicdedup.matcher import Matches
from musicdedup.planner import build_plan
from musicdedup.state import apply_lock, generation, read_history
from musicdedup.web.access import AccessPolicy
from musicdedup.web.server import App

SONG = replace(FLAC16, artist='Example Ensemble', title='Study')


def plan_for(result, matches):
    return {**build_plan(result, matches, global_tracks=True), 'global_tracks': build_tracks(result, matches),
            'scan_id': 'test-scan', 'generation': ''}


def files(plan):
    return {t['path']: t for f in plan['folders'].values() for t in f['tracks']}


def accepted(plan, confirmed=False):
    return {g['id']: {'keep': g['keep'], 'confirmed': confirmed} for g in plan['global_tracks']['groups']}


def test_quality_and_direct_switch(lib):
    keep = lib.add('Collection/reference.flac', make_fp(1), SONG)
    lib.add('Collection/unique.flac', make_fp(2), SONG)
    copy = lib.add('Single/renamed.flac', make_fp(1), SONG)
    lossy = lib.add('Single/take.mp3', make_fp(1), replace(MP3_320, artist=SONG.artist, title=SONG.title))
    lib.add('Collection/third.flac', make_fp(3), SONG)
    result, matches, _ = lib.scan()
    plan = plan_for(result, matches)
    detail = plan['global_tracks']
    assert (detail['pairs'], detail['matched'], detail['total']) == (3, 3, 5)
    [group] = detail['groups']
    assert group['keep'] == keep and not group['risks']
    moves = track_removals(plan, files(plan), {'1': {'keep': copy}})
    assert {r['path'] for r in moves} == {lossy, keep}
    group['edges'] = [e for e in group['edges'] if lossy not in e]
    with pytest.raises(DecisionError, match='direct'):
        track_removals(plan, files(plan), {'1': {'keep': copy}})


def test_chain_and_protected_pairs(lib):
    for name in 'abcdef':
        lib.add(f'{name}/record.flac', make_fp(1), SONG)
    result, _, _ = lib.scan()
    a, b, c, d, e, f = sorted(result.tracks, key=lambda t: t.path)
    matches = Matches()
    for left, right, gap in [(a, b, False), (b, c, False), (c, d, True)]:
        matches.same[left][right] = matches.same[right][left] = Comparison(0, 0, 0, gap=gap)
    matches.variants.append((a, e, Comparison(.05, .3, 0)))
    matches.weak[e].add(f)
    matches.weak[f].add(e)
    detail = build_tracks(result, matches)
    assert {n['kind'] for n in detail['protected']} == {'Gap', 'Variant'}
    assert detail['weak_pairs'] == 1
    [group] = detail['groups']
    assert set(group['members']) == {a.path, b.path}
    assert group['risks']


@pytest.mark.parametrize('name', ['Live', 'Remix', 'Acoustic', 'Instrumental', '和声伴奏', 'English Version'])
def test_risky_versions_need_individual_decision(lib, name):
    lib.add('A/take.flac', make_fp(1), SONG)
    lib.add(f'B/take-{name}.flac', make_fp(1), replace(SONG, title='Other title', damaged=True))
    result, matches, _ = lib.scan()
    plan = plan_for(result, matches)
    assert 'Different title tags' in plan['global_tracks']['groups'][0]['risks']
    with pytest.raises(DecisionError, match='risk'):
        track_removals(plan, files(plan), accepted(plan))
    assert len(track_removals(plan, files(plan), accepted(plan, True))) == 1


def test_cache_coverage_prunes_and_rechecks(lib, tmp_path):
    a, b = lib.album('Folder', [1, 1])
    cache = Cache(str(tmp_path / 'cache.db'))
    lib.scan(cache=cache)
    result, matches, _ = lib.scan(cache=cache)
    assert build_tracks(result, matches)['cached'] == 2
    Path(a).unlink()
    lib.add('Folder/02.flac', make_fp(2), size=4000)
    result, matches, _ = lib.scan(cache=cache)
    assert build_tracks(result, matches)['cached'] == 0
    assert not cache.known(a) and cache.known(b)
    cache.close()


def test_http_review_move_restart_and_conflict(lib, tmp_path):
    import threading

    from musicdedup.web.server import make_server

    a = Path(lib.add('A/song.flac', make_fp(1), SONG))
    b = Path(lib.add('B/copy.flac', make_fp(1), SONG))
    art = Path(lib.extra('B/cover.jpg'))
    lyric = Path(lib.extra('B/copy.lrc'))
    result, matches, _ = lib.scan()
    plan = plan_for(result, matches)
    dest, state = tmp_path / 'quarantine', str(tmp_path / 'state')
    path = tmp_path / 'plan.json'
    path.write_text(json.dumps(plan))
    def app():
        return App(str(path), AccessPolicy(), state_dir=state, cache_path=None, move_to=str(dest), allow_delete=False)
    srv = make_server(app(), '127.0.0.1', 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f'http://127.0.0.1:{srv.server_port}'
        _, session = call(base, '/api/session')
        def post(endpoint, body):
            return call(base, '/api/' + endpoint, body, session['csrf'])
        _, data = call(base, '/api/tracks')
        stamp = {'scan_id': data['scan_id'], 'revision': 0}
        body = {**stamp, 'updates': accepted(plan)}
        with apply_lock(state):
            assert post('tracks/review', body)[0] == 409
        assert post('tracks/review', body)[0] == 200
        assert post('tracks/review', body)[0] == 409
        assert app().load_decisions()['groups'] == {}
        assert json.loads(next(Path(state).glob('track-review-*.json')).read_text())['choices'] == accepted(plan)
        stamp['revision'] = 1
        assert post('tracks/apply', stamp)[0] == 400
        original = a.read_bytes(), b.read_bytes()
        _, job = post('tracks/apply', {**stamp, 'dry_run': True})
        assert wait_job(base, job['job'])['counts'] == {'moved': 1}
        assert not dest.exists() and not read_history(state)
        collision = dest / 'music' / 'B' / b.name
        collision.parent.mkdir(parents=True)
        collision.write_bytes(b'existing')
        _, job = post('tracks/apply', {**stamp, 'album_impact': True})
        done = wait_job(base, job['job'])
        assert done['counts'] == {'moved': 1} and art.exists() and lyric.exists()
        assert not b.exists() and a.read_bytes() == original[0] and collision.read_bytes() == b'existing'
        assert generation(state) and call(base, '/api/tracks')[0] == 409
        with pytest.raises(PlanError, match='library changed'):
            apply_plan(plan, mode='move', move_to=str(dest), state_dir=state)
        b.write_bytes(b'new')
        assert undo(done['journal'], state_dir=state).counts['skipped'] == 1
        assert b.read_bytes() == b'new'
        b.unlink()
        assert undo(done['journal'], state_dir=state).counts['restored'] == 1
        assert b.read_bytes() == original[1] and read_history(app().state_dir)[-1]['op'] == 'undo'
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.mark.parametrize('change', ['keeper', 'remove'])
def test_stale_file_aborts_whole_track_operation(lib, tmp_path, change):
    lib.album('Set', [1, 1, 1])
    result, matches, _ = lib.scan()
    plan = plan_for(result, matches)
    moves = track_removals(plan, files(plan), accepted(plan, True))
    changed = moves[-1]['keep'] if change == 'keeper' else moves[-1]
    Path(changed['path']).write_bytes(b'changed')
    with pytest.raises(PlanError, match='changed'):
        apply_plan({**plan, 'removals': moves, 'tracks_only': True}, mode='move', move_to=str(tmp_path / 'q'))
    assert not (tmp_path / 'q').exists()



def test_act_on_and_interrupted_move_recovery(lib, tmp_path):
    import shutil

    lib.album('Collection', [1, 1])
    result, matches, _ = lib.scan()
    plan = plan_for(result, matches)
    moves = track_removals(plan, files(plan), accepted(plan, True))
    live = tmp_path / 'live'
    shutil.copytree(lib.root, live)
    source = Path(moves[0]['path'])
    operated = live / source.relative_to(lib.root)
    original = operated.read_bytes()
    done = apply_plan({**plan, 'removals': moves, 'tracks_only': True}, mode='move', move_to=str(tmp_path / 'q'),
                      act_on={lib.root: str(live)})
    assert done.counts == {'moved': 1}
    assert source.read_bytes() == original and not operated.exists()
    # Simulate loss of the completion record after the successful rename.
    journal = Path(done.journal)
    lines = journal.read_text().splitlines()
    assert [json.loads(s)['op'] for s in lines] == ['start', 'prepare', 'move']
    journal.write_text('\n'.join(lines[:-1]) + '\n')
    assert undo(str(journal)).counts == {'restored': 1}
    assert operated.read_bytes() == original


def test_album_mutation_invalidates_track_snapshot(lib, tmp_path):
    lib.album('First', [1, 2])
    lib.album('Second', [1, 2])
    result, matches, album = lib.scan()
    combined = plan_for(result, matches)
    state = str(tmp_path / 'state')
    quarantine = str(tmp_path / 'quarantine')
    assert apply_plan(album, mode='move', move_to=quarantine, state_dir=state).counts['moved'] == 2
    tracks = {**combined, 'tracks_only': True,
              'removals': track_removals(combined, files(combined), accepted(combined, True))}
    with pytest.raises(PlanError, match='library changed'):
        apply_plan(tracks, mode='move', move_to=quarantine, state_dir=state)


def test_executor_rejects_unrelated_keeper(lib, tmp_path):
    first, copy, unique = lib.album('Album', [1, 1, 2])
    result, matches, _ = lib.scan()
    plan = plan_for(result, matches)
    tracks = files(plan)
    removal = {**tracks[copy], 'keep': tracks[unique], 'group': '1', 'reason': 'global-track'}
    with pytest.raises(PlanError, match='direct same-audio'):
        apply_plan({**plan, 'tracks_only': True, 'removals': [removal]}, mode='move', move_to=str(tmp_path / 'q'))
    assert all(Path(p).exists() for p in (first, copy, unique))


def test_dsd_and_pcm_do_not_compete_on_encoded_resolution(lib):
    dsd = lib.add('Album/reference.dsf', make_fp(1), replace(SONG, bits=1, sample_rate=2822400), album='Study')
    lib.add('Loose/other.flac', make_fp(1), SONG)
    result, matches, _ = lib.scan()
    [group] = build_tracks(result, matches)['groups']
    assert group['keep'] == dsd
    assert group['recommendation'] == 'more complete tags'
    assert 'DSD and PCM encodings require listening review' in group['risks']
