import { api } from '../api.js';
import { h, backupBox, toast, guard, confirmDialog } from '../ui.js';
import { sel, done, onSelect } from '../selection.js';
import { go } from '../components.js';

// Edit many songs, albums or artists at once: the fields you fill in are set on every song; blank ones are left alone.
export default async function () {
  const root = h('div', { class: 'stack' }, h('h2', null, 'Edit several at once'));
  const picked = [...sel.items.values()];
  if (!picked.length) {
    root.append(h('p', { class: 'muted' }, 'Nothing is selected. Open the Library, press Select, click the artists, albums or songs you want, then choose Edit selected.'),
      h('button', { class: 'btn', onclick: () => go('#/library/artists') }, 'Go to the library'));
    return root;
  }
  const names = picked.map((p) => p.label || `${p.kind} ${p.id}`);
  root.append(h('p', { class: 'muted' }, `${picked.length} selected (${['artist', 'album', 'track'].map((k) => { const n = picked.filter((p) => p.kind === k).length; return n ? `${n} ${k}${n > 1 ? 's' : ''}` : ''; }).filter(Boolean).join(', ')}): `,
    names.slice(0, 8).join(', '), names.length > 8 ? '…' : ''),
    h('p', { class: 'muted small' }, 'Artists and albums mean all of their songs. Fill in only what should be the same for every song.'));

  const field = (label, ph, list) => { const i = h('input', { type: 'text', placeholder: ph, list: list || null }); return { i, row: h('label', { class: 'stack' }, h('span', { class: 'muted small' }, label), i) }; };
  const aa = field('Album artist', 'e.g. Action Bronson & The Alchemist');
  const al = field('Album', 'e.g. Rare Chandeliers');
  const ar = field('Artist', 'leave blank to keep each song\'s own');
  const disc = h('input', { type: 'number', min: 1, placeholder: 'leave blank' });
  const dl = h('datalist', { id: 'bulk-artists' });
  ar.i.setAttribute('list', 'bulk-artists'); aa.i.setAttribute('list', 'bulk-artists');
  api.artists().then((l) => dl.append(...l.slice(0, 3000).map((a) => h('option', { value: a.name })))).catch(() => {});
  const cb = (label, on) => { const c = h('input', { type: 'checkbox' }); c.checked = on; return { c, row: h('label', { class: 'row' }, c, h('span', null, label)) }; };
  const num = cb('Read the track number from the start of the title ("4. Name" becomes track 4, title "Name")', true);
  const strip = cb('Remove the artist name from the end of the title ("Name - Artist" becomes "Name")', true);
  const move = cb('Move the files to match (Artist / Album / 01 - Title)', true);
  const backup = backupBox();
  const out = h('div', { class: 'stack' });
  root.append(dl, aa.row, al.row, ar.row, h('label', { class: 'stack' }, h('span', { class: 'muted small' }, 'Disc'), disc), num.row, strip.row, move.row,
    h('label', { class: 'row' }, backup, h('span', null, 'I have backed up my music folder')));

  const body = (extra = {}) => ({
    items: picked.map((p) => ({ kind: p.kind, id: p.id })),
    artist: ar.i.value.trim() || null, albumartist: aa.i.value.trim() || null, album: al.i.value.trim() || null,
    discnumber: disc.value ? Number(disc.value) : null,
    number_from_title: num.c.checked, strip_artist_from_title: strip.c.checked, move: move.c.checked, ...extra,
  });

  const prev = h('button', { class: 'btn' }, 'Preview');
  const save = h('button', { class: 'btn primary' }, 'Save');
  let lastRes = null;
  const show = (res) => {
    const rows = res.rows;
    const bad = rows.filter((r) => !['ok', 'no change'].includes(r.status));
    out.replaceChildren(
      h('p', { class: 'muted' }, `${rows.length} songs. ${rows.filter((r) => r.status === 'ok').length} will change${bad.length ? `, ${bad.length} cannot be changed (${[...new Set(bad.map((r) => r.status))].join('; ')})` : ''}.`),
      h('div', { class: 'stack' }, rows.slice(0, 300).map((r) => h('div', { class: 'card' },
        h('div', null, r.after?.title ? `${r.title}  →  ${r.after.title}` : r.title),
        h('div', { class: 'muted small' }, Object.entries(r.after || {}).filter(([k]) => k !== 'title').map(([k, v]) => `${k}: ${v}`).join(' · ') || r.status),
        r.to_full ? h('div', { class: 'mono small' }, r.to_full) : r.move_status && r.move_status !== 'ok' ? h('div', { class: 'muted small' }, 'File stays: ' + r.move_status) : null))),
      rows.length > 300 ? h('p', { class: 'muted small' }, `…and ${rows.length - 300} more`) : null);
  };
  prev.onclick = guard(prev, async () => {
    out.replaceChildren(h('p', { class: 'muted' }, 'Working out the changes…'));
    try { show(await api.bulkPreview(body())); } catch (e) { out.replaceChildren(h('p', { class: 'err' }, e.message)); }
  });
  save.onclick = guard(save, async () => {
    if (!backup.checked) { toast('Tick the backup box first', 'error'); return; }
    if (!(await confirmDialog('Save changes', `Change ${picked.length} selected item(s)${move.c.checked ? ' and move their files' : ''}?`, 'Save'))) return;
    try {
      const r = await api.bulkApply(body({ confirm_backup: true }));
      lastRes = r;
      const undo = h('button', { class: 'btn' }, 'Undo this');
      undo.onclick = guard(undo, async () => { await api.editUndo(r.tag_batch, r.rename_batch); toast('Undone. Plex is rescanning.'); undo.remove(); });
      out.replaceChildren(h('p', null, `Changed ${r.written} songs${r.moved ? `, moved ${r.moved} files` : ''}. Plex is rescanning, so the library can take a few minutes to show it.`),
        r.errors?.length ? h('p', { class: 'err' }, `${r.errors.length} problems: ` + r.errors.slice(0, 3).map((e) => e.error || e).join('; ')) : null, undo,
        h('button', { class: 'btn', onclick: () => { done(); go('#/library/artists'); } }, 'Finish'));
    } catch (e) { toast(e.message, 'error'); }
  });
  root.append(h('div', { class: 'row' }, prev, save), out);
  return root;
}
