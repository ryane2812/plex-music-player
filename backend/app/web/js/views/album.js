import { api } from '../api.js';
import { iconLabel } from '../icons.js';
import { h, toast } from '../ui.js';
import { trackTable, artImg, shuffle, go, albumMenu, groupBadge, selectButton } from '../components.js';
import * as P from '../player.js';

export default async function ({ params: [id] }) {
  const tracks = await api.albumTracks(id);
  const t0 = tracks[0] || {};
  const root = h('div');
  const mins = Math.round(tracks.reduce((s, t) => s + t.duration_s, 0) / 60);
  root.append(h('div', { class: 'hero' }, artImg(t0.thumb, 400),
    h('div', null, h('div', { class: 'muted small' }, 'ALBUM'), h('h2', null, id ? groupBadge('album', id) : null, t0.album || 'Album'),
      h('div', null, t0.artist_id ? h('a', { href: `#/artist/${t0.artist_id}` }, t0.artist) : t0.artist, h('span', { class: 'muted' }, ` · ${tracks.length} songs · ${mins} min`)),
      h('div', { class: 'row', style: { marginTop: '14px' } },
        h('button', { class: 'btn primary', onclick: () => P.playQueue(tracks, 0, t0.album) }, iconLabel('play', 'Play')),
        h('button', { class: 'btn', onclick: () => P.playQueue(shuffle(tracks), 0, t0.album) }, 'Shuffle'),
        h('button', { class: 'btn', title: 'Endless songs that sound like this album', onclick: async () => { try { toast('Starting radio…'); await P.startRadio('album', id); } catch (e) { toast(e.message, 'error'); } } }, iconLabel('music', 'Radio')),
        h('button', { class: 'btn', onclick: () => go(`#/rename/album/${id}`) }, 'Rename files…'),
        selectButton(),
        t0.id ? h('button', { class: 'btn', onclick: () => go(`#/tags/${t0.id}`) }, 'Edit tags and cover') : null))));
  root.append(trackTable(tracks, { source: t0.album, album: false, afterChange: () => go(location.hash) }));
  api.flags().then((fl) => {
    const ids = new Set(fl.filter((f) => f.flag === 'explicit').map((f) => f.track_id));
    const n = tracks.filter((t) => ids.has(t.id)).length;
    const row = root.querySelector('.hero .row');
    if (n && row) row.append(h('a', { class: 'btn', href: `#/explicit/${id}` }, `Fix explicit (${n})`));
  }).catch(() => {});
  return root;
}
