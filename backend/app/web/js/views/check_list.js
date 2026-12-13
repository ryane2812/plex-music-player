import { icon, iconLabel } from '../icons.js';
import { api } from '../api.js';
import { h, toast, guard, confirmDialog, fmtTime, fmtMB } from '../ui.js';
import { artImg, go, rankBadge } from '../components.js';
import * as P from '../player.js';

// the last folders and the file name, which is where two copies usually differ
const shortPath = (p) => p.split('/').filter(Boolean).slice(-3).join(' / ');
const asTrack = (i) => ({ id: i.id, title: i.title, artist: i.artist, artist_id: i.artist_id, album: i.album, album_id: i.album_id, number: i.number, duration_s: i.duration_s, thumb: i.thumb });

export default async function ({ params: [kind] }) {
  const titles = { duplicates: 'Duplicates', unplayable: "Won't play", 'missing-tags': 'Missing tags' };
  const root = h('div', { class: 'stack' }, h('a', { href: '#/checks', class: 'muted' }, '‹ Checks'), h('h2', null, titles[kind] || kind));
  const list = h('div', { class: 'stack' });
  root.append(list);
  const reload = () => go('#/checks/' + kind + '?' + Date.now()) ;
  let bucket = 'review';   // duplicates: start with the ones that need a look
  let dupRes = kind === 'duplicates' ? await api.checkList(kind, '?bucket=all') : null;
  const data = dupRes ? dupRes.groups : await api.checkList(kind);
  const trash = async (ids, msg) => {
    if (!(await confirmDialog('Move to trash', msg || `Move ${ids.length} file(s) to the cleanup trash? You can restore them from the trash.`, 'Move to trash'))) return false;
    const r = await api.deleteFiles(ids); toast(`Moved ${r.moved} file(s). Plex is rescanning.`); return true;
  };
  if (!data.length && kind !== 'duplicates') list.append(h('p', { class: 'muted' }, 'Nothing found.'));

  if (kind === 'duplicates') {
    const counts = dupRes.counts;
    const summary = h('div', { class: 'card stack' });
    const listenLine = h('div', { class: 'small muted' });
    // the model looks at the groups that need a look: same recording (and which copy to keep) or different versions
    const aiRow = h('div', { class: 'row' });
    const aiText = h('span', { class: 'small muted grow' });
    const aiBtn = h('button', { class: 'btn' }, iconLabel('wand', `Ask AI about ${dupRes.ai_left} groups`));
    aiBtn.disabled = !dupRes.ai_left;
    const aiStop = h('button', { class: 'btn small', style: { display: 'none' } }, 'Stop');
    const aiShow = h('button', { class: 'btn small', style: { display: 'none' } }, 'Show answers so far');
    aiShow.onclick = guard(aiShow, async () => { dupRes = await api.checkList('duplicates', '?bucket=all'); drawGroups(); });
    aiStop.onclick = guard(aiStop, async () => { await api.dupAiStop(); toast('Stopping after the groups being asked now.'); });
    aiBtn.onclick = guard(aiBtn, async () => {
      try { const r = await api.dupAiStart(); if (!r.started) { toast('Nothing left to ask about.'); return; } } catch (e) { toast(e.message || String(e), 'error'); return; }
      pollAi(await api.dupAiStatus());
    });
    aiRow.append(aiBtn, aiText, aiShow, aiStop);
    const pollAi = (st) => {
      if (!root.isConnected || !st) return;
      if (st.running) {
        aiBtn.disabled = true; aiStop.style.display = ''; aiShow.style.display = '';
        aiText.textContent = `Asking your model: ${st.done} of ${st.total} groups done. It only suggests; nothing is trashed until you press a button.`;
        setTimeout(async () => { try { pollAi(await api.dupAiStatus()); } catch (e) { /* page left */ } }, 4000);
      } else if (aiStop.style.display === '') {
        aiStop.style.display = 'none'; aiShow.style.display = 'none';
        api.checkList('duplicates', '?bucket=all').then((r) => { dupRes = r; drawGroups(); aiText.textContent = (st.error ? `Stopped: ${st.error}. ` : 'Done. ') + `The model answered ${r.ai_answered} groups; use the AI chips to go through them.`; aiBtn.disabled = !r.ai_left; });
      } else if (dupRes.ai_answered) {
        aiText.textContent = `The model has answered ${dupRes.ai_answered} groups so far. Its suggestion is shown on each group.`;
      }
    };
    // identical-looking pairs: Prex listens to both in the background and finds the clean one
    const pollListening = (st) => {
      if (!root.isConnected || !st) return;
      const ties = dupRes.groups.filter((g) => g.listenable).length;
      const whisper = String(st.whisper || '').startsWith('unavailable') ? ' Word check (Whisper) is unavailable, so only muted and bleeped words are found.' : '';
      if (st.running) {
        listenLine.textContent = `Listening for clean copies: ${st.done} of ${st.total} pairs…${whisper}`;
        setTimeout(async () => { try { pollListening(await api.cleanDetectStatus()); } catch (e) { /* page left */ } }, 3000);
      } else if (listenLine.textContent.startsWith('Listening')) {
        api.checkList('duplicates', '?bucket=all').then((r) => { dupRes = r; listenLine.textContent = 'Finished listening.' + whisper; drawGroups(); });
      } else if (ties) {
        const redo = h('button', { class: 'btn small' }, 'Listen again');
        redo.onclick = guard(redo, async () => { const r = await api.cleanDetectRedo(); if (r.started) pollListening(await api.cleanDetectStatus()); else toast('Nothing left to listen to.'); });
        listenLine.replaceChildren(`Prex listened to ${ties} same-length pairs for muted, bleeped or missing explicit words. The explicit copy is suggested first; otherwise the album copy beats an EP or single unless its quality is clearly worse.${whisper} `, redo);
      }
    };
    const chips = h('div', { class: 'chips' });
    const inBucket = (g) => bucket === 'all' || g.bucket === bucket || (bucket === 'ai-same' && g.ai?.verdict === 'same') || (bucket === 'ai-diff' && g.ai?.verdict === 'different');
    const drawGroups = () => {
      for (const c of [...list.children]) c.remove();
      const shown = dupRes.groups.filter(inBucket);
      if (!shown.length) list.append(h('p', { class: 'muted' }, bucket === 'safe' ? 'No safe groups.' : 'Nothing here.'));
      shown.slice(0, 150).forEach(renderGroup);
      if (shown.length > 150) list.append(h('p', { class: 'muted' }, `Showing the first 150 of ${shown.length}. Settle these and reload for more.`));
      P.ensureRanks(shown.slice(0, 150).flatMap((g) => g.items.map((i) => i.id)).slice(0, 500));
    };
    const chip = (key, label) => h('button', { class: 'btn' + (bucket === key ? ' sel' : ''), onclick: (e) => { bucket = key; [...chips.children].forEach((c) => c.classList.remove('sel')); e.currentTarget.classList.add('sel'); drawGroups(); } }, label);
    chips.append(chip('review', `Needs a look (${counts.review})`), chip('safe', `Safe to settle (${counts.safe})`), chip('all', `All (${counts.safe + counts.review})`));
    const aiSame = dupRes.groups.filter((g) => g.ai?.verdict === 'same').length, aiDiff = dupRes.groups.filter((g) => g.ai?.verdict === 'different').length;
    if (aiSame) chips.append(chip('ai-same', `AI: same recording (${aiSame})`));
    if (aiDiff) chips.append(chip('ai-diff', `AI: different versions (${aiDiff})`));
    const bulk = h('button', { class: 'btn primary' }, `Trash the extra copies in all ${counts.safe} safe groups`);
    bulk.disabled = !counts.safe;
    bulk.onclick = guard(bulk, async () => {
      const plan = await api.checkSafeDupes();
      const ex = plan.sample[0];
      const eg = ex ? `\n\nFor example: keep ${ex.keep.artist} - ${ex.keep.album} - ${ex.keep.title} (${(ex.keep.codec || '').toUpperCase()} ${ex.keep.bitrate || ''} kbps), remove ${ex.remove.map((r) => (r.codec || '').toUpperCase() + ' ' + (r.bitrate || '') + ' kbps').join(', ')}.` : '';
      if (!(await confirmDialog('Trash the extra copies', `${plan.groups} groups are the same recording (same artist, album and title, same length) with one clearly better copy. This moves ${plan.remove.length} worse copies to the cleanup trash and keeps the better ones. Nothing is erased, you can restore from Library cleanup, Trash.${eg}`, `Move ${plan.remove.length} files`))) return;
      let moved = 0, failed = 0;
      for (let i = 0; i < plan.remove.length; i += 100) {
        bulk.textContent = `Moving… ${moved + failed} of ${plan.remove.length}`;
        try { const r = await api.deleteFiles(plan.remove.slice(i, i + 100)); moved += r.moved; failed += r.errors.length; } catch (e) { failed += Math.min(100, plan.remove.length - i); }
      }
      toast(`Moved ${moved} files to the trash.${failed ? ' ' + failed + ' could not be moved.' : ''} Plex is rescanning.`, failed ? 'error' : undefined);
      reload();
    });
    summary.append(h('b', null, `${counts.safe + counts.review} groups of duplicates`),
      h('span', { class: 'muted small' }, `${counts.safe} are certainly the same recording with one clearly better copy (lossless over lossy, a much higher bitrate, the only copy you have played, or an explicit copy next to clean or unmarked ones), and none of the copies being removed has a like (or plays, except where an explicit copy is kept). ${counts.review} need a look: different album, different length, flagged, or no clear winner.`),
      bulk, listenLine, aiRow, chips);
    pollAi(dupRes.ai);
    pollListening(dupRes.listening);
    const playAll = h('button', { class: 'btn', title: 'Plays every copy of the groups shown, one after the other. Skips here never count for or against a song.' }, iconLabel('play', 'Play these (skips do not count)'));
    playAll.onclick = () => {
      const shown = dupRes.groups.filter(inBucket);
      const tracks = shown.flatMap((g) => g.items.map(asTrack));
      if (!tracks.length) return;
      P.playQueue(tracks, 0, 'Duplicates', { noLog: true });
      toast('Playing the copies one after another. Skipping here does not change any rankings.');
    };
    chips.append(playAll);
    root.insertBefore(summary, list);
    drawGroups();
    function renderGroup(g) {
    {
      // no suggestion on a tie (identical copies are often a clean and an explicit version): you pick after listening
      let keepId = (g.items.find((i) => i.keep) || {}).id || null;
      const ref = g.items.find((i) => i.keep) || g.items[0];  // only for comparing lengths and names
      const card = h('div', { class: 'card dupgroup' });
      const trashBtn = h('button', { class: 'btn small primary' }, 'Trash the others');
      trashBtn.onclick = guard(trashBtn, async () => {
        const kept = g.items.find((i) => i.id === keepId);
        if (!(await trash(g.items.filter((i) => i.id !== keepId).map((i) => i.id)))) return;
        if (kept && kept.guess === 'explicit' && !kept.explicit) api.explicitMark(kept.id, true).catch(() => {});
        card.remove();
      });
      const delAll = h('button', { class: 'btn small delete', title: 'Move every copy to the cleanup trash' }, 'Delete both');
      delAll.onclick = guard(delAll, async () => { if (await trash(g.items.map((i) => i.id), `Move all ${g.items.length} copies of "${ref.title}" to the cleanup trash? You will have none of this song left, but you can restore them from the trash.`)) card.remove(); });
      const both = h('button', { class: 'btn small' }, 'Keep both');
      both.onclick = guard(both, async () => { await api.checkIgnore('duplicate', g.key); card.remove(); });
      const playBoth = h('button', { class: 'btn small', title: 'Play each copy in turn (does not count as plays)', onclick: () => P.playQueue(g.items.map(asTrack), 0, 'Duplicates', { noLog: true }) }, iconLabel('play', 'Play copies', 18));
      card.append(h('div', { class: 'row duphead' }, h('b', { class: 'grow ellipsis' }, `${ref.artist || ''} — ${ref.title}`), playBoth, trashBtn, both, delAll));
      if (g.ai && !g.items.some((i) => i.guess === 'explicit')) {
        const k = g.ai.keep && g.items.find((i) => i.id === g.ai.keep);
        if (g.ai.verdict === 'same' && k) keepId = k.id;
        const what = g.ai.verdict === 'same' ? (k ? `same recording, keep the copy on "${k.album}"` : 'same recording') : 'different versions, keeping both makes sense';
        card.append(h('div', { class: 'small ' + (g.ai.sure === 'high' ? 'ok' : 'err') }, `AI (${g.ai.sure === 'high' ? 'sure' : 'not sure, check this one'}): ${what}. ${g.ai.reason || ''}`));
      }
      const guessed = g.items.find((i) => i.guess === 'explicit');
      if (guessed) card.append(h('div', { class: 'small ok' }, `Prex listened to both copies: ${g.reason.replace('sounds explicit: ', '')} in the other one, so it suggests keeping this one. Listen to check, then Trash the others (Prex also marks the kept file explicit).`));
      else if (g.tie && g.listened) card.append(h('div', { class: 'small muted' }, `${g.reason}. Listen, then press Explicit on the explicit copy and Prex suggests trashing the other.`));
      else if (g.tie) card.append(h('div', { class: 'small muted' }, g.items.length === 2 ? 'Same quality. Prex is listening to both copies to find the clean one…' : 'Same quality. Listen, then press Explicit on the explicit copy and Prex suggests trashing the other.'));
      else if (!keepId) card.append(h('div', { class: 'small muted' }, 'No clear better copy. Listen and pick the one to keep.'));
      const boxes = [];
      const paint = () => { trashBtn.disabled = !keepId; boxes.forEach(({ id, box, btn }) => { box.classList.toggle('keep', id === keepId); btn.textContent = id === keepId ? 'Keeping' : 'Keep this'; btn.classList.toggle('sel', id === keepId); }); };
      // every copy reads Artist - Album - Song; whatever differs from the suggested copy is marked, so it is easy to see what is the same
      const part = (v, r) => h('span', { class: (v || '') !== (r || '') ? 'differs' : '' }, v || '(none)');
      for (const it of g.items) {
        const canvas = h('canvas', { class: 'dupwave' });
        const btn = h('button', { class: 'btn small', onclick: () => { keepId = it.id; paint(); } }, 'Keep this');
        const exBtn = it.explicit ? null : h('button', { class: 'btn small', title: 'This copy is the explicit version: write the explicit mark into the file' }, 'Explicit');
        if (exBtn) exBtn.onclick = guard(exBtn, async () => { await api.explicitMark(it.id, true); toast('Marked explicit.'); dupRes = await api.checkList('duplicates', '?bucket=all'); drawGroups(); });
        const diff = Math.abs(it.duration_s - ref.duration_s) >= 0.5 ? `${it.duration_s > ref.duration_s ? '+' : '−'}${Math.abs(it.duration_s - ref.duration_s).toFixed(1)}s` : '';
        const box = h('div', { class: 'duprow' },
          canvas,
          h('div', { class: 'grow dupinfo' },
            h('div', { class: 'ellipsis' }, it.flag === 'explicit' ? h('span', { class: 'flagmark', title: 'Flagged: needs explicit version' }, icon('needsexplicit', 18)) : null, it.explicit ? h('span', { class: 'flagmark', title: 'Explicit' }, icon('explicit', 18)) : null, it.clean ? h('span', { class: 'muted small' }, '(clean) ') : null, rankBadge(it.id), part(it.artist, ref.artist), ' - ', part(it.album, ref.album), ' - ', part(it.title, ref.title)),
            it.path ? h('div', { class: 'small muted ellipsis', title: it.path }, shortPath(it.path)) : null,
            h('div', { class: 'small muted' }, [fmtTime(it.duration_s), (it.codec || '').toUpperCase(), it.bitrate ? `${it.bitrate} kbps` : '', fmtMB(it.size), `${it.plays} plays`, it.release].filter(Boolean).join(' · '),
              diff ? h('span', { class: 'err' }, `  ${diff} vs ${keepId ? 'suggested' : 'first copy'}`) : null, it.keep ? h('span', { class: 'ok' }, '  Suggested to keep') : null,
              it.guess === 'explicit' ? h('span', { class: 'ok' }, '  Sounds explicit') : it.guess === 'clean' ? h('span', { class: 'err' }, '  Sounds clean') : null)),
          h('button', { class: 'btn small', onclick: () => P.playQueue([asTrack(it)], 0, 'Check', { noLog: true }) }, 'Listen'), exBtn, btn);
        box.dataset.id = it.id;
        boxes.push({ id: it.id, box, btn });
        card.append(box);
        api.audioPeaks(it.id, 0, 0, 80).then((p) => {
          const w = canvas.clientWidth || 160, hh = canvas.clientHeight || 28, dpr = devicePixelRatio || 1;
          canvas.width = w * dpr; canvas.height = hh * dpr;
          const c = canvas.getContext('2d'); c.scale(dpr, dpr); c.fillStyle = '#3dd6c4';
          const bw = w / p.points.length;
          p.points.forEach((v, i) => { const hh2 = Math.max(1, v * hh); c.fillRect(i * bw, (hh - hh2) / 2, Math.max(1, bw - 1), hh2); });
        }).catch(() => {});
      }
      paint();
      list.append(card);
    }
    }
    // the copy that is playing stands out, and the list follows it as you skip
    const marks = () => {
      const id = P.current()?.id;
      for (const el of list.querySelectorAll('.duprow')) el.classList.toggle('nowplaying', el.dataset.id === String(id));
      return list.querySelector('.duprow.nowplaying');
    };
    const onTrack = () => { if (!root.isConnected) { P.off('track', onTrack); return; } const el = marks(); if (el) el.scrollIntoView({ block: 'center', behavior: 'smooth' }); };
    P.on('track', onTrack);
    marks();
  } else {
    let filter = 'All';
    const chips = h('div', { class: 'chips' });
    const draw = () => {
      list.replaceChildren(...data.filter((i) => filter === 'All' || (i.detail || '').includes(filter)).slice(0, 400).map((i) => {
        const card = h('div', { class: 'card row' }, artImg(i.thumb, 80, 'art', 48),
          h('div', { class: 'grow' }, h('b', { class: 'ellipsis' }, i.title), h('div', { class: 'muted small ellipsis' }, [i.artist, i.album].filter(Boolean).join(' · ')),
            h('div', { class: 'small ' + (kind === 'unplayable' ? 'err' : 'muted') }, i.detail || '')),
          h('button', { class: 'btn small', onclick: () => P.playQueue([asTrack(i)], 0, 'Check', { noLog: true }) }, 'Listen'),
          h('a', { class: 'btn small', href: `#/tags/${i.id}` }, 'Edit tags'),
          (() => { const b = h('button', { class: 'btn small danger' }, 'Delete'); b.onclick = guard(b, async () => { if (await trash([i.id])) card.remove(); }); return b; })(),
          (() => { const b = h('button', { class: 'btn small' }, 'Ignore'); b.onclick = guard(b, async () => { await api.checkIgnore(kind === 'unplayable' ? 'unplayable' : 'missing', i.id); card.remove(); }); return b; })());
        return card;
      }));
    };
    if (kind === 'missing-tags') {
      for (const f of ['All', 'No album', 'No artist', 'No track number']) chips.append(h('button', { class: 'btn' + (f === 'All' ? ' sel' : ''), onclick: (e) => { filter = f; [...chips.children].forEach((c) => c.classList.remove('sel')); e.currentTarget.classList.add('sel'); draw(); } }, f));
      root.insertBefore(chips, list);
    }
    draw();
  }
  return root;
}
