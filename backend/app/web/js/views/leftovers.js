import { api } from '../api.js';
import { h, toast, guard, confirmDialog } from '../ui.js';

export default async function () {
  const rows = await api.leftovers();
  const purge = h('button', { class: 'btn' }, 'Clear old Plex entries');
  purge.onclick = guard(purge, async () => {
    const r = await api.purgeOld();
    toast(r.removed ? `Removed ${r.removed} old Plex entr${r.removed > 1 ? 'ies' : 'y'}.` : 'No old Plex entries to remove.');
  });
  const root = h('div', { class: 'stack' }, h('h2', null, 'Leftover folders'),
    h('div', { class: 'card stack' }, h('div', null, 'After a move, Plex can keep the old song listed even though its file is gone. This removes those old entries, only when the old file is really gone and the new one is there.'), purge),
    h('p', { class: 'muted' }, 'Folders in your music library with no songs anywhere inside. Empty ones are deleted. Ones holding only covers or other files go to the hidden .pmp-trash folder, not erased.'));
  if (!rows.length) { root.append(h('p', { class: 'muted' }, 'No leftover folders.')); return root; }
  const boxes = rows.map((r) => {
    const cb = h('input', { type: 'checkbox' }); cb.checked = true;
    const what = r.file_count ? `${r.file_count} file(s): ${r.files.slice(0, 6).join(', ')}${r.file_count > 6 ? '…' : ''}` : 'empty';
    root.append(h('label', { class: 'card row' }, cb, h('div', { class: 'grow' }, h('div', { class: 'mono small ellipsis' }, r.plex_path), h('div', { class: 'muted small' }, what))));
    return { cb, r };
  });
  const btn = h('button', { class: 'btn' }, 'Remove the ticked folders');
  btn.onclick = guard(btn, async () => {
    const paths = boxes.filter((b) => b.cb.checked).map((b) => b.r.path);
    if (!paths.length) return;
    if (!(await confirmDialog('Remove folders', `Remove ${paths.length} folder(s)?`, 'Remove'))) return;
    const res = await api.removeLeftovers(paths);
    toast(`Removed ${res.removed}, moved ${res.trashed} to the trash folder.${res.errors.length ? ' ' + res.errors.length + ' skipped.' : ''}`);
    location.reload();
  });
  root.prepend(btn);
  return root;
}
