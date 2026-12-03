import { api } from '../api.js';
import { h, toast, guard, confirmDialog } from '../ui.js';
import * as P from '../player.js';

export default async function ({ params: [id] }) {
  const rows = await api.artistSuggest(id);
  const root = h('div', null, h('a', { href: '#/cleanup/artists', class: 'muted' }, '‹ Messy artists'), h('h2', null, 'Fix tags'),
    h('p', { class: 'muted' }, 'Fields start with the folder and file name suggestion. Change anything, untick songs to leave them alone, then save to the files.'));
  const table = h('div', { class: 'stack' });
  const forms = [];
  for (const r of rows) {
    const cur = r.current || {}, sug = r.suggested || {};
    const inc = h('input', { type: 'checkbox', checked: r.found && r.writable });
    const f = {
      artist: h('input', { type: 'text', value: sug.artist ?? cur.artist ?? '' }),
      albumartist: h('input', { type: 'text', value: sug.albumartist ?? cur.albumartist ?? '' }),
      album: h('input', { type: 'text', value: sug.album ?? cur.album ?? '' }),
      title: h('input', { type: 'text', value: sug.title ?? cur.title ?? '' }),
      tracknumber: h('input', { type: 'number', value: sug.tracknumber ?? String(cur.tracknumber || '').split('/')[0] }),
    };
    forms.push({ r, inc, f });
    table.append(h('div', { class: 'card stack' },
      h('div', { class: 'row' }, inc, h('b', { class: 'grow ellipsis' }, r.plex_title),
        h('button', { class: 'btn small', onclick: () => P.playQueue([{ id: r.track_id, title: r.plex_title, duration_s: 0 }], 0, 'Cleanup') }, 'Listen')),
      h('div', { class: 'muted small mono' }, r.path),
      !r.found ? h('div', { class: 'err small' }, 'Not visible to the backend (check MUSIC_HOST_PATH).') : (!r.writable ? h('div', { class: 'err small' }, 'Read-only.') : null),
      h('div', { class: 'grid', style: { gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: '8px' } },
        h('label', { class: 'field' }, h('span', null, 'Artist'), f.artist), h('label', { class: 'field' }, h('span', null, 'Album artist'), f.albumartist),
        h('label', { class: 'field' }, h('span', null, 'Album'), f.album), h('label', { class: 'field' }, h('span', null, 'Title'), f.title),
        h('label', { class: 'field' }, h('span', null, 'Track #'), f.tracknumber))));
  }
  const backup = h('input', { type: 'checkbox' });
  const result = h('p', { class: 'ok' });
  const save = h('button', { class: 'btn primary' }, 'Save to files');
  save.onclick = guard(save, async () => {
    if (!backup.checked) { toast('Tick the backup box first.', 'error'); return; }
    const changes = forms.filter((x) => x.inc.checked).map(({ r, f }) => ({
      track_id: r.track_id, artist: f.artist.value || null, albumartist: f.albumartist.value || null,
      album: f.album.value || null, title: f.title.value || null, tracknumber: f.tracknumber.value ? Number(f.tracknumber.value) : null }));
    if (!changes.length) { toast('Nothing ticked.'); return; }
    const res = await api.applyTags(changes, true);
    result.replaceChildren(`Wrote ${res.written} file(s), ${res.skipped} unchanged. Plex is rescanning. `,
      res.batch_id ? h('button', { class: 'btn small', onclick: async () => { await api.undoTags(res.batch_id); result.textContent = 'Restored the original tags.'; } }, 'Undo') : '');
  });
  root.append(table, h('label', { class: 'row' }, backup, 'I have backed up my music folder'), save, result);
  return root;
}
