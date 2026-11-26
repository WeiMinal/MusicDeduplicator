"""Optional, disjoint track groups built from direct Chromaprint comparisons."""

from __future__ import annotations

import os
import re
import unicodedata
from collections import defaultdict
from itertools import combinations

from .decisions import DecisionError
from .fingerprint import Comparison
from .matcher import Matches
from .scanner import ScanResult, Track

_VERSION = re.compile(r'\b(live|remix|mix|acoustic|instrumental|karaoke|inst|edit|demo|version|ver|vocal|concert|'
                      r'backing|english|japanese|korean|mandarin|cantonese)\b|'
                      r'伴奏|和声|和聲|现场|現場|翻唱|語版|语版', re.I)


def _normal(value: str) -> str:
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


def _is_dsd(track: Track) -> bool:
    return track.path.lower().endswith(('.dsf', '.dff'))


def _rank(t: Track, scan: ScanResult, *, mixed_encoding: bool = False) -> tuple:
    info = t.info
    tags = sum(bool(getattr(info, tag, None)) for tag in ('artist', 'title', 'album', 'track'))
    folder = scan.folders[t.folder]
    lossless, clean, bits, rate, channels, bitrate = t.quality()
    if mixed_encoding:
        bits = rate = 0
    return (bool(info and not info.damaged), lossless, clean, bits, rate, channels, bitrate,
            tags, not folder.problems, len(folder.tracks))


def _recommendation(keeper: Track, other: Track, scan: ScanResult, mixed_encoding: bool) -> str:
    criteria = ('clean decode', 'lossless encoding', 'decoder health', 'encoded bit depth',
                'encoded sample rate', 'channel count', 'encoded bitrate', 'more complete tags',
                'folder without reported problems', 'larger observed album track list')
    first_rank = _rank(keeper, scan, mixed_encoding=mixed_encoding)
    other_rank = _rank(other, scan, mixed_encoding=mixed_encoding)
    for label, first, second in zip(criteria, first_rank, other_rank, strict=True):
        if first != second:
            return label
    return 'equivalent measured quality and context; stable path order'


def _risks(a: Track, b: Track) -> set[str]:
    issues = set()
    for key in ('title', 'artist'):
        values = [_normal(getattr(t.info, key, '')) for t in (a, b)]
        if not all(values):
            issues.add(f'Missing {key} tag')
        elif values[0] != values[1]:
            issues.add(f'Different {key} tags')
    for t in (a, b):
        if t.info and t.info.damaged:
            issues.add('Decoder reported damaged audio')
        if _VERSION.search(' '.join((os.path.basename(t.folder), os.path.basename(t.path),
                                     getattr(t.info, 'title', ''),
                                     getattr(t.info, 'album', '')))):
            issues.add('Version label in path or tags')
    if _is_dsd(a) != _is_dsd(b) and a.info and b.info and a.info.lossless and b.info.lossless:
        issues.add('DSD and PCM encodings require listening review')
    elif a.info and b.info and a.info.lossless and b.info.lossless and (
        (a.info.bits, a.info.sample_rate) != (b.info.bits, b.info.sample_rate)
    ):
        issues.add('Different lossless resolutions; source mastering is unknown')
    if getattr(a.info, 'channels', 0) != getattr(b.info, 'channels', 0):
        issues.add('Different channel layouts')
    return issues


def build_tracks(scan: ScanResult, matches: Matches) -> dict:
    neighbors = defaultdict(set)
    protected = set()
    notes = []

    def protect(a, b, kind, ber):
        notes.append({'a': a.path, 'b': b.path, 'kind': kind, 'ber': ber})
        protected.update((a, b))

    same_count = 0
    for a, others in matches.same.items():
        for b, c in others.items():
            if a.path >= b.path:
                continue
            same_count += 1
            if c.gap:
                protect(a, b, 'Gap', c.ber)
            else:
                neighbors[a].add(b)
                neighbors[b].add(a)
    for a, b, c in matches.variants:
        protect(a, b, 'Variant', c.ber)

    # Build disjoint cliques. Switching to any member still requires a direct
    # edge to every removal. Cross-clique edges never become removal evidence.
    ordered = sorted(neighbors, key=lambda t: t.path)
    ordered.sort(key=lambda t: _rank(t, scan), reverse=True)
    priority = {t: n for n, t in enumerate(ordered)}
    assigned = set()
    groups = []
    for keeper in ordered:
        if keeper in assigned:
            continue
        members = [keeper]
        candidates = neighbors[keeper] - assigned
        while candidates:
            other = min(candidates, key=priority.__getitem__)
            members.append(other)
            candidates = candidates.intersection(neighbors[other])
        if len(members) < 2:
            continue
        mixed_encoding = len({_is_dsd(t) for t in members if t.info and t.info.lossless}) > 1
        if mixed_encoding:
            members.sort(key=lambda t: t.path)
            members.sort(key=lambda t: _rank(t, scan, mixed_encoding=True), reverse=True)
            keeper = members[0]
        assigned.update(members)
        risks = set()
        edges = []
        for a, b in combinations(members, 2):
            c = matches.same[a][b]
            edges.append([a.path, b.path, c.ber, c.max_block_ber])
            risks.update(_risks(a, b))
        if any(t in protected for t in members):
            risks.add('A member also has a gap or edited-version match')
        if any(neighbors[t].difference(members) for t in members):
            risks.add('Additional direct matches outside this group')
        groups.append({'id': str(len(groups) + 1), 'members': [t.path for t in members],
                       'keep': keeper.path, 'recommendation': _recommendation(keeper, members[1], scan, mixed_encoding),
                       'edges': edges, 'risks': sorted(risks)})
    return {'groups': groups, 'protected': notes, 'matched': len(matches.same), 'pairs': same_count,
            'valid': sum(t.usable for t in scan.tracks), 'cached': scan.stats['valid cache hits'],
            'total': len(scan.tracks), 'variants': len(matches.variants),
            'weak_pairs': sum(map(len, matches.weak.values())) // 2}


def track_removals(plan: dict, tracks: dict, choices: dict) -> list[dict]:
    groups = {g['id']: g for g in plan['global_tracks']['groups']}
    moves = []
    if not isinstance(choices, dict):
        raise DecisionError('Invalid track decisions')
    for gid, choice in choices.items():
        if gid not in groups:
            raise DecisionError('Unknown track group; refresh the plan')
        if choice == 'skip':
            continue
        group = groups[gid]
        keep = choice.get('keep') if isinstance(choice, dict) else None
        if keep not in group['members']:
            raise DecisionError('Choose a keeper from this group')
        if group['risks'] and choice.get('confirmed') is not True:
            raise DecisionError('Review the risk reasons for this group first')
        direct = {b if a == keep else a for a, b, ber, worst in group['edges']
                  if keep in (a, b) and Comparison(ber, worst, 0).kind == 'same'}
        for path in group['members']:
            if path == keep:
                continue
            if path not in direct:
                raise DecisionError('Missing direct same-audio comparison')
            moves.append({**tracks[path], 'keep': tracks[keep], 'reason': 'global-track', 'group': gid})
    removed = {r['path'] for r in moves}
    if len(removed) != len(moves) or any(r['keep']['path'] in removed for r in moves):
        raise DecisionError('Conflicting keeper and removal decisions')
    return moves
