import { api } from '../api.js';
import { h, toast, guard, confirmDialog, when } from '../ui.js';

export default async function () {
  const rows = await api.trash();
  const root = h('div', { class: 'stack' }, h('h2', null, 'Trash'),
    h('p', { class: 'muted' }, 'Deleted files wait here inside the music folder (.pmp-trash). Restore puts them back where they were.'));
  if (!rows.length) { root.append(h('p', { class: 'muted' }, 'The trash is empty.')); return root; }
  const empty = h('button', { class: 'btn danger' }, 'Erase everything in the trash for good');
  empty.onclick = guard(empty, async () => {
    if (!(await confirmDialog('Erase for good', 'This permanently deletes these files. It cannot be undone.', 'Erase'))) return;
    await api.emptyTrash(); toast('Trash emptied.'); location.reload();
  });
  root.append(empty, ...rows.map((r) => {
    const b = h('button', { class: 'btn small' }, 'Restore');
    const card = h('div', { class: 'card row' }, h('div', { class: 'grow' }, h('b', { class: 'ellipsis' }, r.title), h('div', { class: 'muted small mono ellipsis' }, r.original_path), h('div', { class: 'muted small' }, when(r.deleted_at))), b);
    b.onclick = guard(b, async () => { await api.restore(r.id); card.remove(); toast('Restored. Plex is rescanning.'); });
    return card;
  }));
  return root;
}
