import { api } from '../api.js';
import { h, toast } from '../ui.js';
import { tile, albumMenu, artistTracks, shuffle, go } from '../components.js';
import * as P from '../player.js';

export default async function ({ params: [id] }) {
  const albums = await api.artistAlbums(id);
  const name = albums[0]?.artist || 'Artist';
  const root = h('div');
  const play = (sh) => async () => {
    try { const t = await artistTracks(id); P.playQueue(sh ? shuffle(t) : t, 0, name); } catch (e) { toast(e.message, 'error'); }
  };
  root.append(h('h2', null, name),
    h('div', { class: 'row', style: { marginBottom: '8px' } },
      h('button', { class: 'btn primary', onclick: play(false) }, '▶ Play all'),
      h('button', { class: 'btn', onclick: play(true) }, 'Shuffle'),
      h('button', { class: 'btn', onclick: () => go(`#/rename/artist/${id}`) }, 'Rename files…')),
    h('h3', null, 'Albums'),
    h('div', { class: 'grid' }, albums.map((a) => tile({ thumb: a.thumb, title: a.title, sub: a.year ? String(a.year) : '', href: `#/album/${a.id}`, onMenu: (x, y) => albumMenu(a, x, y) }))));
  return root;
}
