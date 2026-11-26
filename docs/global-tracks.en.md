# Global track review

Open **Global Tracks → Scan global tracks** on a dashboard configured with `--library`, or run
`musicdedup scan /library --global-tracks --workers 2 --cache /data/fingerprints.db -o /data/plan.json`.
Open that plan with `musicdedup serve`. The scan uses the existing cache, validates entries against the current walk and fingerprints new or changed files. The percentage shown is the fraction of scanned files with a usable fingerprint reused from the cache at the start. Valid fingerprints also include newly computed results. The album Overview and Review remain the default. CLI apply continues to act on the album plan.

**Review.** Groups contain mutually direct same-audio matches. Each file belongs to at most one group. For a match chain, the planner can leave additional copies in place. Pair totals include these relationships and gap matches. The proposed move count sums the non-keeper members of reviewable groups. Variant and gap comparisons can be auditioned separately. Low-information matches cannot establish a track group.

Use search and filters to narrow the list. Left and right arrows navigate groups. **A/B compare** opens the existing synchronized player and waveforms. **Keep this instead** both selects and accepts that copy. **Keep all** skips the group. **Undo decision** returns it to unreviewed. Safe bulk acceptance applies only to visible, undecided groups. Flagged decisions require individual confirmation. Title and artist tags can be wrong or absent. A version label flags a direct match for listening. Missing labels cannot rule out another performance or language.

Recommendations prefer clean audio, then encoded quality, tag completeness and folder context. A larger observed track list is a tie-breaker. The scanner cannot establish release completeness, identify upsampling or establish lossless provenance. Review the paths and listen before choosing a keeper.

**Apply.** Inspect the list of affected files and run a dry run. A move requires acknowledgement of the album impact. A keeper elsewhere preserves the recording but the album loses the file at its original path. Track review moves audio only. Shared artwork, sidecars and directories stay in place. Quarantine on the same disk does not reclaim disk capacity. History can undo journaled moves. Resolve conflicting files separately before retrying an undo. Prefer a filesystem that supports exclusive renames.

## Existing installations

Keep the original scan roots, live mapping, cache path, plan path and per-user state directory. Preserve the configured runtime user, mount permissions and authentication settings. Use `python3 -c 'from musicdedup.state import default_state_dir; print(default_state_dir())'` **inside the existing container** to locate state. Review files and history are read in place. New track decisions use separate files keyed by scan ID. Each new global scan requires a fresh track review. The two review modes share a scan snapshot, quarantine, operation lock and history. Running a regular scan produces an album-only snapshot.

The cache layout is unchanged from 2.1.2 (SQLite user_version 3). Check the schema on a stopped-service backup before changing versions. Unknown schemas are rebuilt by the existing scanner. Stop the service before copying the entire data directory, including SQLite WAL and SHM files if present. Preserve journals in quarantine. Keep backups outside the source checkout.

## Linux ARM64 Docker

The Dockerfile packages the checked-in dashboard. Its default runtime installs Debian's FFmpeg and Chromaprint tools. Build on the target or on a builder configured for linux/arm64. To use an existing runtime containing python3, numpy, mutagen, tqdm, ffmpeg and fpcalc, add `--build-arg RUNTIME_IMAGE=YOUR_LOCAL_IMAGE`. BuildKit skips the standard stage when using an external runtime. Verify the final decoder versions before replacing an installation.

For the following single-line commands set `HOST` to your SSH destination. On the host, provision directories for the library, writable live mapping, quarantine and state. Set the mount source paths and numeric UID/GID in a private host environment file named `musicdedup.env` outside the checkout. It must define `LIBRARY`, `LIVE`, `QUARANTINE`, `DATA` and `RUN_AS` (uid:gid). Give that user write access only where required. Run the build from a source checkout on the host.

```sh
ssh "$HOST" 'cd "$HOME/MusicDeduplicator" && docker build --platform linux/arm64 -t musicdedup:tracks .'
ssh "$HOST" 'docker run --rm --read-only --entrypoint fpcalc musicdedup:tracks -version'
ssh "$HOST" '. "$HOME/musicdedup.env" && docker run -d --name musicdedup --user "$RUN_AS" --read-only --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp:rw,nosuid,nodev --cpus 1 --memory 512m --pids-limit 96 -e OPENBLAS_NUM_THREADS=1 -p 127.0.0.1:8650:8650 -v "$LIBRARY:/library:ro" -v "$LIVE:/live/library:rw" -v "$QUARANTINE:/quarantine:rw" -v "$DATA:/data:rw" musicdedup:tracks serve /data/plan.json --host 0.0.0.0 --library /library --act-on /library=/live/library --move-to /quarantine --cache /data/fingerprints.db --workers 2'
ssh -L 8650:127.0.0.1:8650 "$HOST" -N
```

Open the forwarded dashboard on localhost port 8650. The example starts a single service on an unused name and port. For an existing service, use its deployment definition with the new image and preserve the **original** state directory (`XDG_STATE_HOME` is the parent of the musicdedup state directory). Reuse its resource limits. Docker stats during a scan and during A/B playback are needed to qualify a particular library, image and device.

**Rollback.** Stop the dashboard and finish or undo journaled moves before switching images. Restore the previous image and deployment settings. A service rollback does not move music back. Restore a saved plan and review snapshot only when the library is in the matching state. Keep post-upgrade journals and history available for recovery. Rescan when file state is uncertain.


## Tests

Run `pytest -q` and `ruff check .` in the development environment. Install ffmpeg and fpcalc for the real-audio tests. To exercise the production dashboard in a browser, install the optional Playwright Python test tool, set `MUSICDEDUP_BROWSER` to a local Chromium executable, and run `pytest -q tests/test_global_browser.py`. All libraries are generated in temporary directories.

## Dashboard language and playback

Choose **简体中文** or **English** in the dashboard header. The language choice is saved in the current browser. Paths and library tags are displayed as stored. Operating system and decoder diagnostics can appear in their original language.

Open **Batch review** to see how many visible low-risk groups and individual files would be accepted. Confirming a group saves a review decision. The execution panel totals *all* accepted groups, including those hidden by the current search or filter. Check the destination and affected paths there before running a simulation.

DSF and DFF playback uses FFmpeg on the server to create a temporary stereo, 16-bit, 44.1 kHz PCM WAV. This preview is for comparing performances. The original file and its fingerprint retain their original format. Allow writable space in the state directory for one preview (up to 400 MiB). Concurrent conversions are serialized, with a two-minute conversion timeout. A new global scan applies the current recommendation rules to existing libraries and reuses valid cached fingerprints. Mixed DSD/PCM lossless groups require individual review.
