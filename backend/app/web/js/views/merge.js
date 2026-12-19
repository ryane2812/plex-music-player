// Merge artists: fold several artists into one. Every song is listed with its title, artist and file location before
// and after. The other names move into the title as "(feat. X)" or "(with X)". Nothing is written until Merge is
// pressed with the backup tick, and the whole merge (or one batch) can be undone from Changes and undo.
import { api } from '../api.js';
import { icon, iconLabel } from '../icons.js';
import { h, toast, guard, backupBox, fmtTime } from '../ui.js';
import * as P from '../player.js';

const quality = (t) => [t.codec ? t.codec.toUpperCase() : '', t.bitrate ? `${t.bitrate} kbps` : ''].filter(Boolean).join(' ');
const KIND_RANK = { album: 0, EP: 1, ep: 1, single: 2 };

// The copy Prex suggests keeping: the explicit one, then the one on an album over an EP or single, then clearly
// better quality. None when nothing sets one apart (same rules as the Duplicates page).
function suggestKeep(ex, inc) {
  if (ex.explicit === 1 && inc.explicit === 0) return 'ex';
  if (inc.explicit === 1 && ex.explicit === 0) return 'inc';
  const ka = KIND_RANK[ex.kind] ?? 0, kb = KIND_RANK[inc.kind] ?? 0;
  if (ka !== kb) return ka < kb ? 'ex' : 'inc';
  if (ex.bitrate && inc.bitrate && Math.abs(ex.bitrate - inc.bitrate) >= 64) return ex.bitrate > inc.bitrate ? 'ex' : 'inc';
  return null;
}

export default async function ({ params: [idsParam] }) {
  const ids = (idsParam || '').split(',').filter(Boolean);
  const root = h('div', { class: 'stack merge' });
  if (ids.length < 2) {
    root.append(h('h2', null, 'Merge artists'),
      h('p', { class: 'muted' }, 'Pick two or more artists first: in the Library press Select, click the artists, then Merge. Or use the merge suggestions in Messy artists.'),
      h('div', { class: 'row' }, h('a', { class: 'btn', href: '#/library/artists' }, 'Go to the library'), h('a', { class: 'btn', href: '#/cleanup/artists/merge' }, 'Merge suggestions')));
    return root;
  }
  let mainId = ids[0];
  let plan = null;
  const off = new Set();          // songs and tag fixes left out
  const dupAct = new Map();       // incoming song id -> old | new | both | all
  const dupKeep = new Map();      // incoming song id -> Set of 'ex' / 'inc' ticked Keep
  const open = new Set();         // duplicate panels shown
  const box = backupBox();

  const head = h('div', { class: 'row wrap', style: { alignItems: 'flex-end', justifyContent: 'space-between' } },
    h('div', { class: 'stack', style: { gap: '4px' } }, h('h2', { style: { margin: 0 } }, 'Merge artists'),
      h('p', { class: 'muted', style: { margin: 0 } }, 'Nothing is written until you press Merge. Untick any song to leave it as it is.')));
  const pick = h('div', { class: 'stack' });
  const songsSec = h('div', { class: 'stack' });
  const fixSec = h('div', { class: 'stack' });
  const foot = h('div', { class: 'mergefoot' });
  root.append(head, pick, songsSec, fixSec, foot);

  async function load() {
    songsSec.replaceChildren(h('p', { class: 'muted' }, 'Working out every song… (reads each file, so a big artist takes a little while)'));
    fixSec.replaceChildren();
    try { plan = await api.mergePreview(mainId, ids); } catch (e) { songsSec.replaceChildren(h('p', { class: 'err' }, e.message)); return; }
    off.clear(); dupAct.clear(); dupKeep.clear(); open.clear();
    for (const s of plan.songs) {
      if (s.status !== 'ok') off.add(s.track_id);
      if (s.dup) {
        off.add(s.track_id);
        open.add(s.track_id);
        const k = suggestKeep(s.dup.existing, s.dup.incoming);
        dupKeep.set(s.track_id, new Set(k ? [k] : []));
      }
    }
    draw();
  }

  const mainName = () => plan?.main.name || '';

  function drawPick() {
    const known = new Map((plan ? plan.artists : []).map((a) => [a.id, a]));
    const artists = ids.map((id) => known.get(id) || { id, name: '…', count: 0 });   // cards keep their place when the main one changes
    const combined = plan && /\s(?:feat\.?|ft\.?|featuring|x|&|\+|and|with)\s|,/i.test(plan.main.name);
    pick.replaceChildren(h('h3', { style: { margin: '8px 0 0' } }, '1. Pick the main artist'),
      h('div', { class: 'mergepick' }, artists.map((a) => {
        const on = a.id === mainId;
        return h('button', { class: 'mergecard' + (on ? ' sel' : ''), 'aria-pressed': String(on),
          onclick: () => { if (a.id !== mainId) { mainId = a.id; load(); drawPick(); } } },
        icon('artist', 40, on),
        h('div', { class: 'stack grow', style: { gap: '2px', textAlign: 'left', minWidth: 0 } },
          h('b', { class: 'ellipsis' }, a.name),
          h('span', { class: 'muted small' }, `${a.count} song${a.count === 1 ? '' : 's'} · ${on ? 'Main artist' : 'Fold in'}`)));
      })),
      combined ? h('p', { class: 'mergehint diff small', style: { margin: 0 } }, `"${plan.main.name}" looks like a combined name. Every song would be filed under it as written, and guests are not moved into the titles. Pick a single artist unless that is what you want.`) : null);
  }

  function tick(id, label, disabled) {
    return h('input', { type: 'checkbox', checked: !off.has(id), disabled, 'aria-label': label,
      onchange: (e) => { if (e.target.checked) off.delete(id); else off.add(id); draw(); } });
  }

  function dupStatus(s) {
    const a = dupAct.get(s.track_id);
    return a === 'old' ? 'Duplicate: this copy goes to Trash' : a === 'new' ? 'Duplicate: replaces the existing copy'
      : a === 'both' ? 'Duplicate: keeping both' : a === 'all' ? 'Duplicate: both copies go to Trash' : 'Possible duplicate: compare copies';
  }

  // the same group as the Duplicates page: tick the copies to keep, then Keep X, trash Y. Applied when you press Merge.
  function dupPanel(s) {
    const copies = [{ key: 'ex', ...s.dup.existing }, { key: 'inc', ...s.dup.incoming }];
    const keep = dupKeep.get(s.track_id);
    const choose = (act) => { dupAct.set(s.track_id, act); if (act === 'old' || act === 'all') off.add(s.track_id); else off.delete(s.track_id); open.delete(s.track_id); draw(); };
    const listen = (i) => P.playQueue(copies.map((c) => ({ id: c.track_id, title: c.title, album: c.album, album_id: c.album_id, duration_s: c.duration_s })), i, `${s.title}: copies`, { noLog: true });
    const goBtn = h('button', { class: 'btn small primary' });
    const n = copies.length - keep.size;
    goBtn.disabled = !keep.size || !n;
    goBtn.textContent = !keep.size ? 'Tick the copies to keep' : !n ? 'Keeping every copy' : `Keep ${keep.size}, trash ${n}`;
    goBtn.onclick = () => choose(keep.has('ex') ? 'old' : 'new');
    const rows = copies.map((c, i) => {
      const row = h('div', { class: 'duprow' + (keep.has(c.key) ? ' keep' : '') });
      const cb = h('input', { type: 'checkbox', checked: keep.has(c.key), 'aria-label': `Keep the copy on ${c.album}`,
        onchange: (e) => { if (e.target.checked) keep.add(c.key); else keep.delete(c.key); draw(); } });
      const trashOne = h('button', { class: 'icon ic', title: 'Send this copy to the trash when you merge', 'aria-label': `Trash the copy on ${c.album}` }, icon('trash', 26, false, true));
      trashOne.onclick = () => choose(c.key === 'ex' ? 'new' : 'old');
      row.append(
        h('label', { class: 'row', style: { gap: '6px' } }, cb, h('span', { class: 'small' }, 'Keep')),
        h('button', { class: 'icon ic', title: 'Listen (not counted as a play or skip)', 'aria-label': `Listen to the copy on ${c.album}`, onclick: () => listen(i) }, icon('play', 26)),
        h('div', { class: 'dupinfo grow' },
          h('div', { class: 'ellipsis' }, c.explicit === 1 ? h('span', { class: 'flagmark', title: 'Explicit' }, icon('explicit', 16)) : c.explicit === 0 ? h('span', { class: 'small muted' }, 'clean') : null, ' ', c.title),
          h('div', { class: 'small muted ellipsis' }, h('a', { href: `#/album/${c.album_id}` }, c.album), ` · ${c.kind}${c.number ? ` · track ${c.number}` : ''} · ${fmtTime(c.duration_s)}${quality(c) ? ` · ${quality(c)}` : ''}`)),
        trashOne);
      return row;
    });
    const all = h('button', { class: 'btn small delete', title: 'Send both copies to the cleanup trash when you merge', onclick: () => choose('all') }, `Trash all ${copies.length} copies`);
    const diff = h('button', { class: 'btn small', title: 'Different songs that share a title: merge this one and keep both', onclick: () => choose('both') }, 'Not duplicates');
    return h('div', { class: 'mergedup' }, h('div', { class: 'card dupgroup' },
      h('div', { class: 'row wrap duphead' }, h('b', { class: 'grow' }, s.title),
        Math.abs((s.dup.existing.duration_s || 0) - (s.dup.incoming.duration_s || 0)) > 10 ? h('span', { class: 'small differs', title: 'More than 10 seconds apart' }, 'Lengths differ: may be different versions') : null,
        suggestKeep(s.dup.existing, s.dup.incoming) ? h('span', { class: 'small muted' }, 'Suggested copy is ticked') : h('span', { class: 'small muted' }, 'No clear best copy: you pick'),
        h('button', { class: 'btn small', onclick: () => listen(0) }, iconLabel('play', 'Play all copies', 18)), diff, all, goBtn),
      rows));
  }

  function draw() {
    if (!plan) return;
    drawPick();
    const main = mainName();
    const folds = plan.artists.filter((a) => a.id !== mainId).length;
    const rows = plan.songs.map((s) => {
      const dup = !!s.dup;
      const bad = s.status !== 'ok';
      const check = bad ? h('span', { class: 'err small' }, s.status)
        : dup ? h('button', { class: 'mergeflag', 'aria-expanded': String(open.has(s.track_id)),
          onclick: () => { if (open.has(s.track_id)) open.delete(s.track_id); else open.add(s.track_id); draw(); } }, dupStatus(s))
          : h('span', { class: 'ok small' }, 'Ready');
      const row = h('div', { class: 'mergerow' + (off.has(s.track_id) ? ' left' : '') },
        h('div', null, dup ? h('input', { type: 'checkbox', checked: !off.has(s.track_id), 'aria-label': `Include ${s.new_title}`,
          onchange: () => { open.add(s.track_id); draw(); } }) : tick(s.track_id, `Include ${s.new_title}`, bad)),
        h('div', { class: 'stack mergecell' },
          s.new_title !== s.title ? h('span', { class: 'was' }, s.title) : null, h('b', null, s.new_title)),
        h('div', { class: 'stack mergecell' }, h('span', { class: 'was' }, s.artist_before), h('span', null, main)),
        h('div', { class: 'stack mergecell mono' },
          h('span', { class: 'muted' }, s.from_full || ''), s.to_full && s.to_full !== s.from_full ? h('span', { class: 'to' }, s.to_full) : h('span', { class: 'muted' }, 'stays where it is')),
        h('div', null, check));
      return [row, dup && open.has(s.track_id) ? dupPanel(s) : null];
    });
    songsSec.replaceChildren(
      h('div', { class: 'row wrap', style: { alignItems: 'baseline' } }, h('h3', { style: { margin: '8px 0 0' } }, '2. Songs being merged'),
        h('span', { class: 'muted small' }, `Artist and album artist become ${main}. Guests move into the title. Files move.`)),
      plan.songs.length ? h('div', { class: 'mergetable card' },
        h('div', { class: 'mergerow head' }, h('div', null, 'Include'), h('div', null, 'Title'), h('div', null, 'Artist / album artist'), h('div', null, 'File location'), h('div', null, 'Check')),
        rows) : h('p', { class: 'muted' }, 'These artists have no songs to merge.'));
    if (plan.tag_fixes.length) {
      fixSec.replaceChildren(
        h('div', { class: 'row wrap', style: { alignItems: 'baseline' } }, h('h3', { style: { margin: '8px 0 0' } }, `3. Track tags already under ${main}`),
          h('span', { class: 'muted small' }, 'These songs stay where they are. Only the artist tag and title change.')),
        h('div', { class: 'mergetable card' }, plan.tag_fixes.map((f) => h('div', { class: 'mergerow fix' + (off.has(f.track_id) ? ' left' : '') },
          h('div', null, tick(f.track_id, `Include ${f.new_title}`)),
          h('div', { class: 'stack mergecell' }, f.new_title !== f.title ? h('span', { class: 'was' }, f.title) : null, h('b', null, f.new_title)),
          h('div', { class: 'stack mergecell' }, h('span', { class: 'was' }, f.artist_before), h('span', null, main)),
          h('div', { class: 'muted small' }, `${f.album || ''} · no file move`)))));
    } else fixSec.replaceChildren();

    const songs = plan.songs.filter((s) => !off.has(s.track_id) && s.status === 'ok').length;
    const fixes = plan.tag_fixes.filter((f) => !off.has(f.track_id)).length;
    const toTrash = [...dupAct.values()].reduce((n, a) => n + (a === 'all' ? 2 : a === 'old' || a === 'new' ? 1 : 0), 0);
    const goBtn = h('button', { class: 'btn primary', disabled: !(songs + fixes + toTrash) }, `Merge ${songs + fixes} change${songs + fixes === 1 ? '' : 's'}`);
    goBtn.onclick = guard(goBtn, async () => {
      if (!box.checked) { toast('Tick that your music folder is backed up first.', 'error'); return; }
      const song_ids = plan.songs.filter((s) => !off.has(s.track_id) || dupAct.get(s.track_id) === 'old' || dupAct.get(s.track_id) === 'all').map((s) => s.track_id);
      const r = await api.mergeApply({ main_id: mainId, artist_ids: ids, song_ids, tag_fix_ids: plan.tag_fixes.filter((f) => !off.has(f.track_id)).map((f) => f.track_id),
        dup_actions: Object.fromEntries(dupAct), confirm_backup: true });
      progress(r.id);
    });
    foot.replaceChildren(
      h('div', { class: 'grow' },
        h('b', null, `Merging ${songs} song${songs === 1 ? '' : 's'} from ${folds} artist${folds === 1 ? '' : 's'} · fixing ${fixes} track tag${fixes === 1 ? '' : 's'}${toTrash ? ` · ${toTrash} file${toTrash === 1 ? '' : 's'} to Trash` : ''}`),
        h('div', { class: 'muted small' }, 'Runs in batches of 25. Undo the whole merge or one batch from Changes and undo.')),
      h('label', { class: 'row small' }, box, 'My music folder is backed up'),
      h('button', { class: 'btn', onclick: () => history.back() }, 'Cancel'), goBtn);
  }

  async function progress(mid) {
    const bar = h('div', { class: 'bar' }, h('div', { style: { width: '4%' } }));
    const line = h('p', { class: 'muted' }, 'Starting…');
    root.replaceChildren(h('h2', null, `Merging into ${mainName()}`), line, bar);
    for (;;) {
      let r;
      try { r = await api.mergeStatus(mid); } catch (e) { line.textContent = e.message; return; }
      if (r.total) bar.firstChild.style.width = `${Math.max(4, Math.round((r.done / r.total) * 100))}%`;
      line.textContent = `${r.step || ''}${r.total ? ` · ${r.done} of ${r.total}` : ''}`;
      if (r.status !== 'running') {
        bar.firstChild.style.width = '100%';
        root.replaceChildren(h('h2', null, r.status === 'done' ? `Merged into ${r.main}` : 'The merge stopped'),
          h('p', null, `${r.songs} song${r.songs === 1 ? '' : 's'} merged, ${r.tag_fixes} track tag${r.tag_fixes === 1 ? '' : 's'} fixed${r.trashed ? `, ${r.trashed} cop${r.trashed === 1 ? 'y' : 'ies'} sent to Trash` : ''}. Plex is rescanning; the old artists disappear once it has read the moved files (a few minutes).`),
          r.errors.length ? h('div', { class: 'card stack' }, h('b', { class: 'err' }, `${r.errors.length} problem${r.errors.length === 1 ? '' : 's'}`),
            r.errors.slice(0, 20).map((e) => h('div', { class: 'small' }, e.error))) : null,
          h('div', { class: 'row wrap' }, h('a', { class: 'btn', href: '#/changes' }, 'Changes and undo'),
            h('a', { class: 'btn', href: '#/cleanup/artists/merge' }, 'More merge suggestions'), h('a', { class: 'btn primary', href: '#/library/artists' }, 'Back to Artists')));
        return;
      }
      await new Promise((res) => setTimeout(res, 1500));
      if (!root.isConnected) return;
    }
  }

  drawPick();
  load();
  return root;
}

