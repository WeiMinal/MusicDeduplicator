<script>
  import { tr } from "../lib/i18n.svelte.js";
  import { onMount } from 'svelte';
  import { api } from '../lib/api.js';
  import { base, bytes, dir, time } from '../lib/format.js';
  import { waitForJob } from '../lib/jobs.js';
  import { openCompare, route } from '../lib/router.svelte.js';
  import { startScan } from '../lib/scan.svelte.js';
  import { store } from '../lib/store.svelte.js';
  import Cover from './Cover.svelte';

  let data = $state(null), message = $state(''), busy = $state(false);
  let query = $state(''), filter = $state('All'), sort = $state('Move size');
  let index = $state(0), confirmMove = $state(false), confirmed = $state(false);
  const filters = ['All', 'Cross-folder', 'Same folder', 'Cross-format', 'Equal quality',
    'High confidence', 'Needs review', 'Reviewed', 'Unreviewed', 'Skipped'];
  async function load() {
    confirmed = false; confirmMove = false;
    try { data = await api.tracks(); message = ''; }
    catch (e) { data = null; message = e.message; }
  }
  onMount(load);
  const choice = g => data.choices[g.id];
  const keeper = g => choice(g)?.keep || g.keep;
  const size = g => g.members.reduce((n,p) => n + (p === keeper(g) ? 0 : data.tracks[p].size), 0);
  const quality = t => [t.lossless, t.bits, t.sample_rate, t.channels, t.lossless ? 0 : t.bitrate].join('/');
  const diversity = g => new Set(g.members.map(p => quality(data.tracks[p]))).size;
  const visible = $derived((data?.groups || []).filter(g => {
    const folders = new Set(g.members.map(dir));
    const flags = [true, folders.size > 1, folders.size < g.members.length,
      new Set(g.members.map(p => p.split('.').pop().toLowerCase())).size > 1, diversity(g) === 1,
      !g.risks.length, !!g.risks.length, !!choice(g), !choice(g), choice(g) === 'skip'];
    return flags[filters.indexOf(filter)] && g.members.some(p => {
      const t = data.tracks[p];
      return [p,t.artist,t.title,t.album].join(' ').toLowerCase().includes(query.trim().toLowerCase());
    });
  }).sort((a,b) => (sort === 'Quality differences' ? diversity(b) - diversity(a) : 0) || size(b) - size(a)));
  const current = $derived(visible[Math.min(index,visible.length-1)]);
  const accepted = $derived(data?.groups.filter(g => choice(g)?.keep) || []);
  const acceptedBytes = $derived(accepted.reduce((total, group) => total + size(group), 0));
  const impact = $derived(accepted.flatMap(g => g.members.filter(p => p !== keeper(g))));
  const safe = $derived(visible.filter(g => !g.risks.length && !choice(g)));
  const stamp = () => ({scan_id:data.scan_id, revision:data.revision});
  async function review(updates) {
    if (busy) return;
    busy = true;
    try { const response = await api.reviewTracks({...stamp(), updates}); Object.assign(data,response); message=''; }
    catch(e) { message=e.message; }
    finally { busy=false; confirmMove=false; confirmed=false; }
  }
  async function apply(dry_run) {
    busy=true;
    try {
      const {job} = await api.applyTracks({...stamp(),dry_run,album_impact:confirmMove});
      const done = await waitForJob(job);
      if (done.state === 'failed') throw new Error(done.error);
      if (!dry_run) data=null;
      const moved = done.counts.moved || 0;
      const resultLabel = moved === 1 ? 'Simulation complete · 1 file would move' : 'Simulation complete · {0} files would move';
      message = tr(dry_run ? resultLabel : 'Move · {0} moved', moved) +
        (done.skipped.length ? ' · '+done.skipped.map(s=>s.path+' '+s.reason).join(', ') : '');
    } catch(e) { message=e.message; }
    finally { busy=false; confirmMove=false; }
  }
  function step(delta) { index=Math.max(0,Math.min(visible.length-1,index+delta)); confirmed=false; }
  function key(e) {
    if (e.repeat || busy || !current || route.query.a || e.target.closest?.('input,select,textarea,button') || e.metaKey || e.ctrlKey) return;
    if (e.key === 'ArrowRight') step(1);
    if (e.key === 'ArrowLeft') step(-1);
    if (e.key === 'a' && (!current.risks.length || confirmed)) keep(keeper(current));
    if (e.key === 'k') review({[current.id]:'skip'});
    if (e.key === 'u' && choice(current)) review({[current.id]:null});
  }
  function keep(path) { review({[current.id]:{keep:path, confirmed:confirmed && current.risks.length>0}}); }
  $effect(() => { current?.id; confirmed=false; });
</script>
<svelte:window onkeydown={key} />
<section class="tracks">
  <header><h1>{tr("Global Tracks")}</h1>
    <button class="btn" disabled={busy || !store.session?.can_scan || store.scan.state==='running'}
      onclick={async()=>{try { await startScan(true); } catch(e){ message=e.message; }}}>{tr("Scan global tracks")}</button>
    <button class="btn" disabled={busy} onclick={load}>{tr("Reload review")}</button>
  </header>
  {#if message}<p role="status">{message}</p>{/if}
  {#if data}
    <div class="summary-grid">
    <div class="panel"><h2>{tr("Fingerprint matches")}</h2>
      <p>{tr("{0} scanned · {1} valid fingerprints · {2} reused from cache ({3}% initial cache coverage)", data.total, data.valid, data.cached, data.total ? (100*data.cached/data.total).toFixed(1) : 0)}</p>
      <p>{tr("{0} matched tracks · {1} same pairs · {2} variant pairs · {3} weak pairs", data.matched, data.pairs, data.variants, data.weak_pairs)}</p>
      {#if data.protected.length}<details><summary>{tr("Protected comparisons ({0})", data.protected.length)}</summary>
        {#each data.protected as link}<p>{tr(link.kind)} · {link.a} / {link.b}
          <button class="btn" onclick={()=>openCompare(link.a,link.b)}>{tr("Compare")}</button></p>{/each}
      </details>{/if}
    </div>
    <div class="panel"><h2>{tr("Suggested moves")}</h2>
      <p>{tr("{0} groups · {1} keepers in groups · {2} files to quarantine · {3} · {4} groups need manual confirmation", data.groups.length, data.groups.length, data.groups.reduce((n,g)=>n+g.members.length-1,0), bytes(data.groups.reduce((n,g)=>n+g.members.reduce((s,p)=>s+(p===g.keep?0:data.tracks[p].size),0),0)), data.groups.filter(g=>g.risks.length).length)}</p>
      <small>{tr("Moving files to quarantine on the same disk leaves disk usage unchanged.")}</small>
    </div>
    </div>
    <div class="controls toolbar">
      <input aria-label={tr("Search tracks")} placeholder={tr("Song, artist or album")} bind:value={query} oninput={()=>index=0} />
      <select aria-label={tr("Filter")} bind:value={filter} onchange={()=>index=0}>{#each filters as f}<option value={f}>{tr(f)}</option>{/each}</select>
      <select aria-label={tr("Sort")} bind:value={sort}><option value="Move size">{tr("Move size")}</option><option value="Quality differences">{tr("Quality differences")}</option></select>
      {#key [query, filter, data.revision].join('/')}
        <details class="batch"><summary>{tr("Batch review")}</summary>
          <button class="btn" disabled={busy || !safe.length} onclick={()=>review(Object.fromEntries(safe.map(g=>[g.id,{keep:g.keep}])))}>{tr("Accept {0} groups ({1} files)", safe.length, safe.reduce((n,g)=>n+g.members.length-1,0))}</button>
        </details>
      {/key}
    </div>
    {#if accepted.length}
      <a class="selection" href="#apply-tracks" onclick={(event) => {
        event.preventDefault();
        document.getElementById('apply-tracks')?.scrollIntoView({block: 'center'});
      }}>{tr("{0} accepted groups · {1} files · {2}", accepted.length, impact.length, bytes(acceptedBytes))}</a>
    {/if}
    {#if current}
      <div class="controls"><button class="btn" disabled={index===0} onclick={()=>step(-1)}>{tr("Previous")}</button>
        <label>{tr("Group")} <select aria-label={tr("Select group")} bind:value={index}>{#each visible as g,i}<option value={i}>{i+1} · {data.tracks[g.keep].title || base(g.keep)}</option>{/each}</select></label>
        <span>{tr("of {0}", visible.length)}</span><button class="btn" disabled={index>=visible.length-1} onclick={()=>step(1)}>{tr("Next")}</button></div>
      <article class="panel review"><h2>{data.tracks[current.keep].title || base(current.keep)}</h2>
        <p>{tr("{0} · {1} proposed", choice(current)==='skip' ? tr("Kept all") : choice(current) ? tr("Accepted") : tr("Awaiting review"), bytes(size(current)))}</p>
        {#if keeper(current) === current.keep}<p>{tr("Recommended over the next-ranked copy for {0}. Source mastering and album completeness are unknown.", tr(current.recommendation))}</p>{:else}<p>{tr("Keeper selected during review.")}</p>{/if}
        {#if current.risks.length}<aside class="risk">
          <strong>{tr("Needs review")}</strong>
          <ul>{#each current.risks as reason}<li>{tr(reason)}</li>{/each}</ul>
          <label><input type="checkbox" bind:checked={confirmed} /> {tr("I reviewed these risks for this group")}</label>
          {#if !confirmed}<small>{tr("Review the risks above to accept or change the keeper.")}</small>{/if}</aside>{/if}
        {#each current.members as path (path)}
          {@const t=data.tracks[path]}
          {@const remove=path!==keeper(current) && choice(current)!=='skip'}
          <div class="track" class:keeper={!remove}><Cover folder={dir(path)} title={t.album || ''} size={52}/>
            <div><strong><span class="stamp">{remove?tr("REMOVE"):tr("KEEP")}</span> · {t.title || base(path)}</strong>
              <p>{tr("{0} · {1} · {2} files in folder", t.artist || tr("Unknown artist"), t.album || base(dir(path)), data.folder_counts[dir(path)])}</p>
              <code>{path}</code>
              <p>{tr("{0} · {1} · {2} · {3} · {4} bit · {5} Hz · {6} kbps · {7} ch · {8}", path.split('.').pop(), t.quality, bytes(t.size), time(t.duration), t.bits || '—', t.sample_rate || '—', Math.round((t.bitrate || 0)/1000), t.channels || '—', t.damaged?tr("Decoder damage"):tr("No reported damage"))}</p>
              {#if remove}<small>{tr("This folder would lose this file. {0}", dir(path) === dir(keeper(current)) ? tr("The keeper remains in this folder.") : tr("The selected keeper is in another folder."))}</small>{/if}
              {#if path!==keeper(current)}
                {@const edge=current.edges.find(([a,b])=>[a,b].includes(path) && [a,b].includes(keeper(current)))}
                <p>{tr("Fingerprint bit error {0}", edge ? (100*edge[2]).toFixed(2)+'%' : tr('unknown'))}</p>
                <button class="btn" onclick={()=>openCompare(keeper(current),path)}>{tr("A/B compare")}</button>
                <button class="btn" disabled={busy || (current.risks.length && !confirmed)} onclick={()=>keep(path)}>{tr("Keep this instead")}</button>
              {/if}
            </div></div>
        {/each}
        <div class="controls"><button class="btn primary" title={tr("Accept (A)")} disabled={busy || (current.risks.length && !confirmed)} onclick={()=>keep(keeper(current))}>{tr("Accept")}</button>
          <button class="btn" title={tr("Keep all (K)")} disabled={busy} onclick={()=>review({[current.id]:'skip'})}>{tr("Keep all")}</button>
          <button class="btn" disabled={busy || !choice(current)} onclick={()=>review({[current.id]:null})}>{tr("Undo decision")}</button></div>
      </article>
    {:else}<p>{tr("No groups match this view.")}</p>{/if}
    {#if impact.length}<div id="apply-tracks" class="panel"><h2>{tr("Apply reviewed moves")}</h2>
      <p>{tr("Includes every accepted group, across all filters.")}</p>
      <p>{tr("Destination")} · <code>{store.session.move_to}</code></p>
      <p>{tr("{0} accepted groups · {1} files · {2}", accepted.length, impact.length, bytes(acceptedBytes))}</p>
      <details><summary>{tr("Affected album folders ({0})", new Set(impact.map(dir)).size)}</summary>
        {#each impact as p}<p>{p}</p>{/each}</details>
      <label><input type="checkbox" bind:checked={confirmMove}/> {tr("I accept that these albums will lose the listed tracks.")}</label>
      <div class="controls"><button class="btn" disabled={busy} onclick={()=>apply(true)}>{tr("Dry run")}</button>
        <button class="btn primary" disabled={busy || !confirmMove || !store.session.move_to} onclick={()=>apply(false)}>{tr("Move to quarantine")}</button></div>
    </div>{/if}
  {/if}
</section>
<style>
  .tracks {max-width:1100px;margin:auto;display:grid;gap:1rem;overflow-wrap:anywhere}
  header,.controls,.track {display:flex;align-items:center;flex-wrap:wrap;gap:.75rem}
  h1 {margin-right:auto} .panel {padding:1.25rem;border:1px solid var(--line);border-radius:var(--radius-sm);background:var(--panel)}
  .controls {margin:.65rem 0} .track {align-items:flex-start;flex-wrap:nowrap;padding:1rem 0;border-top:1px solid var(--line-soft)}
  .track>div,select,input {min-width:0;max-width:100%} p {margin:.5rem 0} code,small {color:var(--ink-2)}
  .summary-grid {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr));gap:1rem}
  .summary-grid h2,.review h2 {margin:0 0 .7rem;font-weight:520}
  .toolbar {padding:.7rem 0;border-block:1px solid var(--line-soft)}
  .toolbar input {flex:1 1 12rem}
  .selection {justify-self:start;color:var(--accent);font-size:.95rem}
  .risk {border-inline-start:3px solid var(--accent);padding:.75rem 1rem;background:var(--panel-2);margin:.8rem 0}
  .risk ul {margin:.4rem 0;padding-inline-start:1.2rem}
  .risk small {display:block;margin-top:.4rem}
  .track .stamp {background:var(--remove-soft);padding:.18rem .4rem;border-radius:4px}
  .track.keeper .stamp {background:var(--keep-soft)}
  .stamp {color:var(--remove);font:600 .73rem var(--font-mono);letter-spacing:.06em}
  .keeper .stamp {color:var(--keep)} h1 {font-weight:520;font-size:clamp(2rem,4vw,3rem)}
  .controls input,.controls select {font:inherit;color:var(--ink);background:var(--panel);border:1px solid var(--line);border-radius:var(--radius-sm);padding:.4rem .65rem}
  .batch summary,summary {cursor:pointer;color:var(--ink-2)} .batch button {margin-top:.5rem}
  .panel>small {display:block;margin:.4rem 0;color:var(--ink-2)}
  @media(max-width:600px){.tracks {gap:.75rem}.panel {padding:1rem}.controls label {max-width:100%}.track {gap:.5rem}}
</style>
