import { api } from '../api.js';
import { h, toast, guard, debounce } from '../ui.js';
import { go } from '../components.js';

export default async function ({ params }) {
  const [scope, id] = params;
  if (!scope) return hub();
  const root = h('div', { class: 'stack' }, h('a', { href: '#/rename', class: 'muted' }, '‹ Rename files'), h('h2', null, 'Rename preview'));
  const p = await api.renamePreview(scope, id);
  root.replaceChildren(h('a', { href: '#/rename', class: 'muted' }, '‹ Rename files'), h('h2', null, p.name),
    h('p', { class: 'muted' }, `${p.will_move} file(s) will move, plus ${p.sidecars} cover/lyrics file(s). Files with incomplete tags are skipped and listed.`));
  const skipped = p.rows.filter((r) => r.status !== 'ok' && r.status !== 'same');
  const rows = p.rows.filter((r) => r.status === 'ok');
  const list = h('div', { class: 'stack' }, rows.slice(0, 300).map((r) => h('div', { class: 'card small mono' },
    h('div', { class: 'muted' }, r.old), h('div', { class: 'ok' }, '→ ' + r.new))));
  if (rows.length > 300) list.append(h('p', { class: 'muted' }, `…and ${rows.length - 300} more.`));
  const backup = h('input', { type: 'checkbox' });
  const result = h('p', { class: 'ok' });
  const apply = h('button', { class: 'btn primary' }, `Rename ${p.will_move} file(s)`);
  apply.disabled = !p.will_move;
  apply.onclick = guard(apply, async () => {
    if (!backup.checked) { toast('Tick the backup box first.', 'error'); return; }
    const r = await api.renameApply(scope, id, true);
    result.replaceChildren(`Moved ${r.moved} file(s). Plex is rescanning; play history re-links itself in a minute or two. `,
      r.batch_id ? h('button', { class: 'btn small', onclick: async () => { await api.renameUndo(r.batch_id); result.textContent = 'Undone.'; } }, 'Undo') : '');
    if (r.errors?.length) result.append(h('div', { class: 'err' }, r.errors.slice(0, 3).map((e) => h('div', null, e.error || String(e)))));
  });
  root.append(h('label', { class: 'row' }, backup, 'I have backed up my music folder'), apply, result, list);
  if (skipped.length) root.append(h('h3', null, `Skipped (${skipped.length})`), h('div', { class: 'stack' }, skipped.slice(0, 100).map((r) =>
    h('div', { class: 'card small' }, h('b', null, r.title), ' ', h('span', { class: 'err' }, r.status), h('div', { class: 'muted mono' }, r.old)))));
  return root;
}

async function hub() {
  const root = h('div', { class: 'stack', style: { maxWidth: '720px' } }, h('h2', null, 'Rename files'),
    h('p', { class: 'muted' }, 'Names files Artist/Album/01 - Title from their tags. Do this after the checks, and start with a single album. You always see a preview first, and a batch can be undone.'));
  const q = h('input', { type: 'search', placeholder: 'Search for an album or artist' });
  const out = h('div', { class: 'stack' });
  q.addEventListener('input', debounce(async () => {
    if (q.value.trim().length < 2) { out.replaceChildren(); return; }
    const r = await api.search(q.value.trim());
    out.replaceChildren(...r.artists.slice(0, 8).map((a) => h('a', { class: 'card', href: `#/rename/artist/${a.id}` }, h('b', null, a.name), h('span', { class: 'muted' }, '  whole artist'))),
      ...r.albums.slice(0, 12).map((a) => h('a', { class: 'card', href: `#/rename/album/${a.id}` }, h('b', null, a.title), h('span', { class: 'muted' }, '  ' + a.artist))));
  }, 250));
  root.append(q, out);
  return root;
}
