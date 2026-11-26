"""Carries out a plan: moves (default) or deletes planned files, and undoes moves.

Before touching a file it is re-checked against the plan: it must still be a
regular file (not a symlink) inside a scanned root, with the size and mtime it had
when scanned, and the copy being kept must still exist unchanged. Anything that
fails a check is skipped and reported. Moves never overwrite. Every action is
written to a journal as it happens, so an interrupted run can still be undone.
"""

from __future__ import annotations

import ctypes
import errno
import json
import logging
import os
import shutil
import stat
import sys
import time
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from .audio import is_audio
from .fingerprint import Comparison
from .planner import PLAN_FORMAT, PLAN_VERSION
from .state import Busy, apply_lock, generation, invalidate_plans, record_history

log = logging.getLogger(__name__)


class PlanError(Exception):
    """The plan or the requested action is unusable; nothing was changed."""


@dataclass
class Result:
    counts: Counter = field(default_factory=Counter)
    bytes_freed: int = 0
    skipped: list[tuple[str, str]] = field(default_factory=list)
    journal: str | None = None


def load_plan(path: str) -> dict:
    try:
        with open(path, encoding='utf-8') as f:
            plan = json.load(f)
    except (OSError, ValueError) as e:
        raise PlanError(f"cannot read plan {path}: {e}") from e
    if plan.get('format') != PLAN_FORMAT or plan.get('version') != PLAN_VERSION:
        raise PlanError(f"{path} is not a musicdedup plan (version {PLAN_VERSION})")
    return plan


def _inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _hidden_below(path: str, root: str) -> bool:
    """True if some folder between root and path starts with '.', which scans skip."""
    return any(part.startswith('.') for part in os.path.relpath(path, root).split(os.sep))


def map_plan(plan: dict, act_on: dict[str, str] | None) -> dict:
    """A copy of the plan with paths under each scanned folder moved to where the
    same files are acted on, e.g. a read-only scan mount -> the live library. Every
    file is still re-checked (size and mtime) at its new path before anything is done."""
    if not act_on:
        return plan
    pairs = sorted(((os.path.realpath(k).rstrip(os.sep), v.rstrip(os.sep)) for k, v in act_on.items()),
                   key=lambda kv: -len(kv[0]))

    def live(path: str) -> str:
        for scanned, target in pairs:
            if _inside(path, scanned):
                return target + path[len(scanned):]
        return path

    def ref(r: dict | None) -> dict | None:
        return None if r is None else {**r, 'path': live(r['path'])}

    out = dict(plan)
    out['roots'] = [live(os.path.realpath(r)) for r in plan['roots']]
    out['removals'] = [{**r, 'path': live(r['path']), 'keep': ref(r.get('keep'))} for r in plan['removals']]
    return out


def _root_labels(roots: list[str]) -> dict[str, str]:
    labels, used = {}, set()
    for r in roots:
        base = os.path.basename(r.rstrip(os.sep)) or 'root'
        label, n = base, 2
        while label in used:
            label, n = f"{base}-{n}", n + 1
        used.add(label)
        labels[r] = label
    return labels


def _matches(ref: dict) -> str | None:
    """Returns why the file no longer matches the plan, or None if it does."""
    try:
        st = os.lstat(ref['path'])
    except FileNotFoundError:
        return 'no longer exists'
    except OSError as e:
        return f'cannot be read ({e.strerror})'
    if stat.S_ISLNK(st.st_mode):
        return 'is now a symlink'
    if not stat.S_ISREG(st.st_mode):
        return 'is no longer a regular file'
    if st.st_size != ref['size'] or st.st_mtime_ns != ref['mtime_ns']:
        return 'has changed since the scan'
    return None


def _unique_destination(dst: str) -> str:
    if not os.path.lexists(dst):
        return dst
    stem, ext = os.path.splitext(dst)
    n = 2
    while os.path.lexists(f"{stem} ({n}){ext}"):
        n += 1
    return f"{stem} ({n}){ext}"


def _exclusive_rename(src: str, dst: str) -> None:
    if os.name == 'nt':
        os.rename(src, dst)  # Windows rejects an existing destination.
        return
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'darwin':
        status = libc.renamex_np(os.fsencode(src), os.fsencode(dst), 4)  # RENAME_EXCL
    elif hasattr(libc, 'renameat2'):
        status = libc.renameat2(-100, os.fsencode(src), -100, os.fsencode(dst), 1)  # RENAME_NOREPLACE
    else:
        raise OSError(errno.ENOTSUP, 'exclusive rename unavailable')
    if status:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), dst)


def move_file(src: str, dst: str, *, exclusive: bool = False) -> None:
    """Moves src to dst without ever replacing an existing dst.

    On one filesystem it is a rename, after checking dst doesn't exist. (A rename,
    not a hard link: through a mergerfs union a rename moves the file on every branch
    that holds it, whereas a link can half-succeed across branches.) Across
    filesystems it is an exclusive-create copy, verified, then the source removed."""
    parent = os.path.dirname(dst)
    os.makedirs(parent, exist_ok=True)
    if os.lstat(src).st_dev == os.stat(parent).st_dev:
        if os.path.lexists(dst):
            raise FileExistsError(errno.EEXIST, 'destination exists', dst)
        if exclusive:
            _exclusive_rename(src, dst)
        else:
            os.rename(src, dst)
        return
    with open(src, 'rb') as fin, open(dst, 'xb') as fout:
        shutil.copyfileobj(fin, fout, 1 << 20)
        fout.flush()
        os.fsync(fout.fileno())
    shutil.copystat(src, dst)
    if os.path.getsize(dst) != os.path.getsize(src):
        os.unlink(dst)
        raise OSError(errno.EIO, 'copy verification failed', dst)
    os.unlink(src)


class _Journal:
    def __init__(self, path: str | None, header: dict):
        self.path = path
        self.f = None
        self.durable = header.get('tracks_only', False)
        if path:
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
            self.f = open(path, 'x', encoding='utf-8')
            self.write({'op': 'start', **header})

    def write(self, entry: dict) -> None:
        if self.f:
            self.f.write(json.dumps(entry) + '\n')
            self.f.flush()
            if self.durable:
                os.fsync(self.f.fileno())

    def close(self) -> None:
        if self.f:
            self.f.close()


def apply_plan(plan: dict, *, mode: str, move_to: str | None = None, dry_run: bool = False,
               journal_path: str | None = None, state_dir: str | None = None,
               user: str | None = None, act_on: dict[str, str] | None = None,
               check_review: Callable[[], None] | None = None) -> Result:
    """Carries out a plan. With state_dir, takes the shared apply lock (so the CLI
    and the dashboard never apply at once) and records the run in the history.
    act_on maps scanned folders to the folders to act on (see map_plan)."""
    if plan.get('tracks_only'):
        edges = {frozenset((a, b)) for g in plan.get('global_tracks', {}).get('groups', [])
                 for a, b, ber, worst in g['edges'] if Comparison(ber, worst, 0).kind == 'same'}
        refs = {t['path']: (t['size'], t['mtime_ns']) for f in plan['folders'].values() for t in f['tracks']}
        for move in plan['removals']:
            keep = move.get('keep') or {}
            if frozenset((move['path'], keep.get('path'))) not in edges:
                raise PlanError('Missing direct same-audio match for the selected keeper')
            for ref in (move, keep):
                if refs.get(ref['path']) != (ref['size'], ref['mtime_ns']):
                    raise PlanError('Track reference differs from the fingerprinted file')
    plan = map_plan(plan, act_on)
    if plan.get('tracks_only'):
        if mode != 'move':
            raise PlanError("Track review supports quarantine moves only")
        removed = {os.path.realpath(r['path']) for r in plan['removals']}
        for r in plan['removals']:
            if (r['reason'] != 'global-track' or not r.get('keep') or not is_audio(r['path'])
                    or os.path.realpath(r['keep']['path']) in removed):
                raise PlanError("Invalid track move or conflicting keeper")
    if state_dir is None:
        return _apply_plan(plan, mode, move_to, dry_run, journal_path, user)
    try:
        with apply_lock(state_dir):
            if check_review:
                check_review()
            if 'generation' in plan and plan['generation'] != generation(state_dir):
                raise PlanError("The library changed after this scan. Rescan before applying.")
            if dry_run:
                return _apply_plan(plan, mode, move_to, True, journal_path, user)
            invalidate_plans(state_dir)
            result = _apply_plan(plan, mode, move_to, False, journal_path, user)
    except Busy as e:
        raise PlanError(str(e)) from e
    record_history(state_dir, {'op': 'apply', 'mode': mode, 'tracks_only': plan.get('tracks_only', False),
                               'journal': result.journal, 'user': user,
                               'plan_created': plan.get('created'), 'counts': dict(result.counts),
                               'bytes': result.bytes_freed, 'skipped': len(result.skipped)})
    return result


def _apply_plan(plan: dict, mode: str, move_to: str | None, dry_run: bool,
                journal_path: str | None, user: str | None) -> Result:
    if mode not in ('move', 'delete'):
        raise PlanError(f"unknown mode {mode!r}")
    roots = [os.path.realpath(r) for r in plan['roots']]
    for r in roots:
        if not os.path.isdir(r):
            raise PlanError(f"scanned folder {r} is not available")

    tracks_only = plan.get('tracks_only', False)
    if tracks_only:
        for removal in plan['removals']:
            for ref in (removal, removal['keep']):
                path = ref['path']
                if path != os.path.realpath(path) or not any(_inside(path, root) for root in roots):
                    raise PlanError('A track is outside the library or traverses a symlink')
                if why := _matches(ref):
                    raise PlanError(f"{path} {why}; rescan before moving tracks")
    stamp = time.strftime('%Y%m%d-%H%M%S')
    if tracks_only:
        stamp += '-' + uuid.uuid4().hex[:8]
    labels = _root_labels(roots)
    if mode == 'move':
        if not move_to:
            raise PlanError("a destination folder is required to move duplicates")
        move_to = os.path.realpath(move_to)
        for r in roots:
            if _inside(r, move_to) or (_inside(move_to, r) and not _hidden_below(move_to, r)):
                raise PlanError(f"the destination {move_to} must be outside the scanned folder {r}, "
                                "or a hidden folder inside it (scans never look inside hidden folders)")
        journal_path = journal_path or os.path.join(move_to, f'musicdedup-journal-{stamp}.jsonl')
    else:
        journal_path = journal_path or os.path.abspath(f'musicdedup-deleted-{stamp}.jsonl')

    # Audio first, then extras (artwork etc.), so an extra is only removed once
    # every audio file in its folder has actually gone.
    removals = sorted(plan['removals'], key=lambda r: (r['reason'] == 'extra', r['path']))
    planned = {r['path'] for r in removals}
    result = Result(journal=None if dry_run else journal_path)
    gone: set[str] = set()   # removed, or would be in a dry run

    def folder_has_audio(d: str) -> bool:
        try:
            names = os.listdir(d)
        except OSError:
            return True
        return any(is_audio(n) and os.path.join(d, n) not in gone for n in names)

    journal = _Journal(None if dry_run else journal_path,
                       {'mode': mode, 'tracks_only': tracks_only, 'move_to': move_to, 'roots': roots, 'time': stamp,
                        'plan_created': plan.get('created'), 'user': user})
    verb = 'Would move' if dry_run and mode == 'move' else (
        'Would delete' if dry_run else ('Moved' if mode == 'move' else 'Deleted'))
    touched_dirs: set[str] = set()
    try:
        for r in removals:
            path = r['path']
            real_parent = os.path.realpath(os.path.dirname(path))
            root = next((x for x in roots if _inside(real_parent, x)), None)
            problem = None
            if root is None:
                problem = 'is outside the scanned folders'
            elif r['reason'] == 'extra' and folder_has_audio(os.path.dirname(path)):
                problem = 'its folder still has audio that is not being removed'
            else:
                problem = _matches(r)
                keep = r.get('keep')
                if problem is None and keep is not None:
                    if not any(_inside(os.path.realpath(keep['path']), x) for x in roots):
                        problem = 'the copy to keep is outside the scanned folders'
                    elif keep['path'] in planned:
                        problem = 'the copy to keep is also planned for removal (inconsistent plan)'
                    elif (why := _matches(keep)) is not None:
                        problem = f"the copy to keep ({keep['path']}) {why}"
            if problem:
                result.skipped.append((path, problem))
                result.counts['skipped'] += 1
                log.warning("Skipping %s: %s", path, problem)
                continue

            if mode == 'move':
                dst = _unique_destination(os.path.join(move_to, labels[root], os.path.relpath(path, root)))
                if tracks_only and os.path.realpath(dst) != dst:
                    result.skipped.append((path, 'quarantine path traverses a symlink'))
                    result.counts['skipped'] += 1
                    continue
                if dry_run:
                    log.info("%s %s -> %s", verb, path, dst)
                else:
                    try:
                        if tracks_only:
                            journal.write({'op': 'prepare', 'src': path, 'dst': dst,
                                           'size': r['size'], 'mtime_ns': r['mtime_ns']})
                            move_file(path, dst, exclusive=True)
                        else:
                            move_file(path, dst)
                    except OSError as e:
                        result.skipped.append((path, f'move failed: {e}'))
                        result.counts['failed'] += 1
                        log.error("Could not move %s: %s", path, e)
                        continue
                    journal.write({'op': 'move', 'src': path, 'dst': dst, 'size': r['size'],
                                   'mtime_ns': r['mtime_ns']})
                    log.info("%s %s -> %s", verb, path, dst)
            else:
                if dry_run:
                    log.info("%s %s", verb, path)
                else:
                    try:
                        os.unlink(path)
                    except OSError as e:
                        result.skipped.append((path, f'delete failed: {e}'))
                        result.counts['failed'] += 1
                        log.error("Could not delete %s: %s", path, e)
                        continue
                    journal.write({'op': 'delete', 'path': path, 'size': r['size'],
                                   'kept': (r.get('keep') or {}).get('path')})
                    log.info("%s %s", verb, path)
            gone.add(path)
            result.counts['moved' if mode == 'move' else 'deleted'] += 1
            result.bytes_freed += r['size']
            touched_dirs.add(os.path.dirname(path))

        if not dry_run and not plan.get("tracks_only"):
            for d in sorted(touched_dirs, key=len, reverse=True):
                root = next(x for x in roots if _inside(os.path.realpath(d), x))
                while _inside(d, root) and d != root:
                    try:
                        os.rmdir(d)  # only succeeds if empty
                    except OSError:
                        break
                    journal.write({'op': 'rmdir', 'path': d})
                    result.counts['empty folders removed'] += 1
                    d = os.path.dirname(d)
    finally:
        journal.close()
    return result


def undo(journal_path: str, dry_run: bool = False, state_dir: str | None = None,
         user: str | None = None) -> Result:
    """Moves files back to where they came from, newest first. Never overwrites."""
    if state_dir is None:
        return _undo(journal_path, dry_run)
    try:
        with apply_lock(state_dir):
            if dry_run:
                return _undo(journal_path, True)
            invalidate_plans(state_dir)
            result = _undo(journal_path, dry_run)
    except Busy as e:
        raise PlanError(str(e)) from e
    record_history(state_dir, {'op': 'undo', 'journal': journal_path, 'user': user,
                               'counts': dict(result.counts), 'skipped': len(result.skipped)})
    return result


def _undo(journal_path: str, dry_run: bool) -> Result:
    try:
        with open(journal_path, encoding='utf-8') as f:
            entries = [json.loads(line) for line in f if line.strip()]
    except (OSError, ValueError) as e:
        raise PlanError(f"cannot read journal {journal_path}: {e}") from e
    if not entries or entries[0].get('op') != 'start':
        raise PlanError(f"{journal_path} is not a musicdedup journal")
    move_to = entries[0].get('move_to')
    result = Result()
    completed = {e['dst'] for e in entries if e.get('op') == 'move'}
    for e in reversed(entries[1:]):
        op = e.get('op')
        if op == 'prepare' and entries[0].get('tracks_only'):
            # The process may have stopped between the rename and the move record.
            if e['dst'] in completed or os.path.lexists(e['src']):
                continue
            op = 'move'
        if op == 'rmdir':
            if not dry_run:
                os.makedirs(e['path'], exist_ok=True)
        elif op == 'move':
            src, dst = e['src'], e['dst']
            if entries[0].get('tracks_only') and (
                not any(_inside(os.path.realpath(src), root) for root in entries[0]['roots'])
                or not _inside(os.path.realpath(dst), move_to)
                or os.path.realpath(src) != src or os.path.realpath(dst) != dst
                or _matches({**e, 'path': dst})
            ):
                result.skipped.append((src, 'journal path or quarantined file has changed'))
                result.counts['skipped'] += 1
            elif os.path.lexists(src):
                result.skipped.append((src, 'something already exists at the original location'))
                result.counts['skipped'] += 1
            elif not os.path.lexists(dst):
                result.skipped.append((src, f'moved copy {dst} is missing'))
                result.counts['skipped'] += 1
            else:
                if not dry_run:
                    try:
                        if entries[0].get('tracks_only'):
                            move_file(dst, src, exclusive=True)
                        else:
                            move_file(dst, src)
                    except OSError as err:
                        result.skipped.append((src, f'restore failed: {err}'))
                        result.counts['failed'] += 1
                        continue
                    d = os.path.dirname(dst)
                    while move_to and _inside(d, move_to) and d != move_to:
                        try:
                            os.rmdir(d)
                        except OSError:
                            break
                        d = os.path.dirname(d)
                log.info("%s %s", 'Would restore' if dry_run else 'Restored', src)
                result.counts['restored'] += 1
                result.bytes_freed += e.get('size', 0)
        elif op == 'delete':
            result.counts['deleted (cannot be restored)'] += 1
    return result
