import { api } from '../api.js';
import { h, backupBox, toast, guard, confirmDialog, debounce } from '../ui.js';
import { sel, done } from '../selection.js';
import { go } from '../components.js';

// Edit many songs, albums or artists at once. Every song is listed with how it is now and how it will be.
// Fields you fill in are set on every song; blank ones are left alone. Title and track can be fixed per song.
export default async function () {
  const root = h('div', { class: 'stack' }, h('h2', null, 'Edit several at once'));
  const picked = [...sel.items.values()];
  if (!picked.length) {
    root.append(h('p', { class: 'muted' }, 'Nothing is selected. Open the Library, press Select, click the artists, albums or songs you want, then choose Edit selected.'),
      h('button', { class: 'btn', onclick: () => go('#/library/artists') }, 'Go to the library'));
    return root;
  }

  const field = (label, ph) => { const i = h('input', { type: 'text', placeholder: ph, list: 'bulk-artists' }); return { i, row: h('label', { class: 'stack' }, h('span', { class: 'muted small' }, label), i) }; };
  const aa = field('Album artist', 'same for every song, e.g. Action Bronson & The Alchemist');
  const ar = field('Artist', 'leave blank to keep each song\'s own');
  const al = field('Album', 'same for every song, e.g. Rare Chandeliers');
  al.i.setAttribute('list', 'bulk-albums');
  const disc = h('input', { type: 'number', min: 1, placeholder: 'blank = leave', style: { maxWidth: '120px' } });
  const dl = h('datalist', { id: 'bulk-artists' });
  const dlAl = h('datalist', { id: 'bulk-albums' });
  let allArtists = [];
  api.artists().then((l) => { allArtists = l; dl.append(...l.slice(0, 3000).map((a) => h('option', { value: a.name }))); }).catch(() => {});
  // the album box offers the albums of the artist typed above, plus matches for what is typed in it
  const fillAlbums = (titles) => dlAl.replaceChildren(...[...new Set(titles)].map((t) => h('option', { value: t })));
  const albumsFor = async (name) => {
    const n = (name || '').trim().toLowerCase();
    if (!n) return;
    try {
      const a = allArtists.find((x) => x.name.toLowerCase() === n);
      if (a) fillAlbums((await api.artistAlbums(a.id)).map((x) => x.title));
    } catch { /* optional */ }
  };
  const albumsSoon = debounce(() => albumsFor(aa.i.value || ar.i.value), 400);
  aa.i.addEventListener('input', albumsSoon); ar.i.addEventListener('input', albumsSoon);
  aa.i.addEventListener('change', () => albumsFor(aa.i.value || ar.i.value));
  al.i.addEventListener('focus', () => { if (!al.i.value) albumsFor(aa.i.value || ar.i.value); });
  al.i.addEventListener('input', debounce(async () => {
    const q = al.i.value.trim();
    if (q.length < 2) return;
    try { fillAlbums((await api.search(q)).albums.map((x) => x.title)); } catch { /* optional */ }
  }, 250));
  fillAlbums(picked.filter((p) => p.kind === 'album').map((p) => p.label).filter(Boolean));
  const cb = (label, on) => { const c = h('input', { type: 'checkbox' }); c.checked = on; return { c, row: h('label', { class: 'row' }, c, h('span', null, label)) }; };
  const num = cb('Read the track number from the start of the title ("4. Name" → track 4, title "Name")', true);
  const strip = cb('Remove the artist name from the end of the title ("Name - Artist" → "Name")', true);
  const move = cb('Move the files to match (Artist / Album / 01 - Title)', true);
  const backup = backupBox();

  const excluded = new Set();
  const overrides = {}; // song id -> { title, tracknumber } typed by hand
  const table = h('div');
  const summary = h('p', { class: 'muted' }, 'Loading the songs…');
  root.append(dl, dlAl, h('p', { class: 'muted small' }, 'Artists and albums mean all of their songs. Fill in only what should be the same for every song. The list below updates as you type.'),
    h('div', { class: 'row wrap' }, h('div', { class: 'grow' }, aa.row), h('div', { class: 'grow' }, ar.row)),
    h('div', { class: 'row wrap' }, h('div', { class: 'grow' }, al.row), h('label', { class: 'stack' }, h('span', { class: 'muted small' }, 'Disc'), disc)),
    num.row, strip.row, move.row, summary, table);

  const body = (extra = {}) => ({
    items: picked.map((p) => ({ kind: p.kind, id: p.id })),
    artist: ar.i.value.trim() || null, albumartist: aa.i.value.trim() || null, album: al.i.value.trim() || null,
    discnumber: disc.value ? Number(disc.value) : null,
    number_from_title: num.c.checked, strip_artist_from_title: strip.c.checked, move: move.c.checked,
    exclude: [...excluded], overrides, ...extra,
  });

  // one cell showing "was → will be" (or just the value when it does not change)
  const diff = (a, b) => {
    const x = a == null ? '' : String(a), y = b == null ? '' : String(b);
    if (x === y) return h('div', { class: 'ellipsis' }, y || '—');
    return h('div', null, h('div', { class: 'muted small ellipsis', style: { textDecoration: 'line-through' } }, x || '—'), h('div', { class: 'ellipsis', style: { color: 'var(--accent)' } }, y || '—'));
  };
  const num0 = (v) => (v == null || v === '' ? '' : String(v).split('/')[0]);

  let rows = [];
  let focusKey = null; // the box being typed in, so a redraw does not take the cursor away
  const draw = () => {
    const live = rows.filter((r) => !excluded.has(r.track_id));
    const changing = live.filter((r) => r.status === 'ok').length;
    const bad = live.filter((r) => !['ok', 'no change'].includes(r.status));
    summary.textContent = `${rows.length} songs. ${changing} will change` + (excluded.size ? `, ${excluded.size} left out` : '') +
      (bad.length ? `, ${bad.length} cannot be changed (${[...new Set(bad.map((r) => r.status))].join('; ')})` : '') + '.';
    const head = h('tr', null, ['', 'Track', 'Title', 'Artist', 'Album artist', 'Album'].map((t) => h('th', null, t)));
    const trs = rows.map((r) => {
      const off = excluded.has(r.track_id);
      const keep = h('input', { type: 'checkbox' }); keep.checked = !off;
      keep.onchange = () => { if (keep.checked) excluded.delete(r.track_id); else excluded.add(r.track_id); refresh(); };
      const ov = overrides[r.track_id] || (overrides[r.track_id] = {});
      const trk = h('input', { type: 'number', min: 0, style: { width: '56px' }, value: ov.tracknumber ?? num0(r.final.tracknumber), disabled: off });
      trk.dataset.k = r.track_id + ':n';
      trk.oninput = () => { ov.tracknumber = trk.value; focusKey = trk.dataset.k; refreshSoon(); };
      const ttl = h('input', { type: 'text', style: { width: '100%', minWidth: '200px' }, value: ov.title ?? (r.final.title || r.title || ''), disabled: off });
      ttl.dataset.k = r.track_id + ':t';
      ttl.oninput = () => { ov.title = ttl.value; focusKey = ttl.dataset.k; refreshSoon(); };
      const ok = r.status === 'ok' || r.status === 'no change';
      const was = r.now.title && r.now.title !== (ov.title ?? r.final.title) ? h('div', { class: 'muted small ellipsis', style: { textDecoration: 'line-through' } }, r.now.title) : null;
      return h('tr', { class: off ? 'muted' : '', style: off ? { opacity: 0.45 } : null },
        h('td', null, keep),
        h('td', null, trk, num0(r.now.tracknumber) !== num0(r.final.tracknumber) && num0(r.now.tracknumber) ? h('div', { class: 'muted small', style: { textDecoration: 'line-through' } }, num0(r.now.tracknumber)) : null),
        h('td', null, ttl, was),
        h('td', null, ok ? diff(r.now.artist, r.final.artist) : r.status),
        h('td', null, ok ? diff(r.now.albumartist, r.final.albumartist) : ''),
        h('td', null, ok ? diff(r.now.album, r.final.album) : ''));
    });
    // each song gets a second line with where its file will go
    const lines = [];
    rows.forEach((r, i) => {
      const off = excluded.has(r.track_id);
      const where = r.to_full ? (r.to_full === r.from_full ? 'file stays where it is' : '→ ' + r.to_full) : (r.move_status && r.move_status !== 'ok' ? 'file stays: ' + r.move_status : '');
      lines.push(trs[i], h('tr', { style: off ? { opacity: 0.45 } : null }, h('td'), h('td', { colSpan: 5, class: 'mono small muted', style: { whiteSpace: 'normal', wordBreak: 'break-all', paddingTop: 0 } }, where)));
    });
    table.replaceChildren(h('div', { style: { overflowX: 'auto' } }, h('table', { class: 'tracks bulk' }, h('thead', null, head), h('tbody', null, lines))));
    if (focusKey) { const el = table.querySelector(`[data-k="${focusKey}"]`); if (el) { el.focus(); try { el.setSelectionRange(el.value.length, el.value.length); } catch {} } focusKey = null; }
  };
  let busy = 0;
  const refresh = async () => {
    const mine = ++busy;
    summary.textContent = 'Working out the changes…';
    try {
      const res = await api.bulkPreview(body());
      if (mine !== busy) return;
      rows = res.rows;
      // keep what the user typed on a row only when it differs from the proposal
      draw();
    } catch (e) { if (mine === busy) summary.textContent = 'Could not load the songs: ' + e.message; }
  };
  const refreshSoon = debounce(refresh, 700);
  for (const el of [aa.i, ar.i, al.i, disc]) el.addEventListener('input', refreshSoon);
  for (const c of [num.c, strip.c, move.c]) c.addEventListener('change', refresh);

  const save = h('button', { class: 'btn primary' }, 'Save');
  const out = h('div', { class: 'stack' });
  save.onclick = guard(save, async () => {
    if (!backup.checked) { toast('Tick the backup box first', 'error'); return; }
    const n = rows.filter((r) => !excluded.has(r.track_id)).length;
    if (!(await confirmDialog('Save changes', `Change ${n} song(s)${move.c.checked ? ' and move their files' : ''}?`, 'Save'))) return;
    try {
      const r = await api.bulkApply(body({ confirm_backup: true }));
      const undo = h('button', { class: 'btn' }, 'Undo this');
      undo.onclick = guard(undo, async () => { await api.editUndo(r.tag_batch, r.rename_batch); toast('Undone. Plex is rescanning.'); undo.remove(); });
      table.replaceChildren();
      out.replaceChildren(h('p', null, `Changed ${r.written} songs${r.moved ? `, moved ${r.moved} files` : ''}. Plex is rescanning, so the library can take a few minutes to show it.`),
        r.errors?.length ? h('p', { class: 'err' }, `${r.errors.length} problems: ` + r.errors.slice(0, 3).map((e) => e.error || e).join('; ')) : null, undo,
        h('button', { class: 'btn', onclick: () => { done(); go('#/library/artists'); } }, 'Finish'));
    } catch (e) { toast(e.message, 'error'); }
  });
  root.append(h('div', { class: 'row' }, h('label', { class: 'row' }, backup, h('span', null, 'I have backed up my music folder')), save), out);
  refresh();
  return root;
}
