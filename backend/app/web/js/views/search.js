import { api } from '../api.js';
import { h } from '../ui.js';
import { tile, trackTable, albumMenu, artistMenu } from '../components.js';

export default async function ({ params: [q] }) {
  const input = document.getElementById('q');
  if (input && input.value !== q) input.value = q;
  const r = await api.search(q);
  const root = h('div', null, h('h2', null, `Results for "${q}"`));
  if (!r.artists.length && !r.albums.length && !r.tracks.length) root.append(h('p', { class: 'muted' }, 'Nothing found.'));
  if (r.artists.length) root.append(h('h3', null, 'Artists'), h('div', { class: 'grid' }, r.artists.map((a) => tile({ thumb: a.thumb, title: a.name, round: true, href: `#/artist/${a.id}`, onMenu: (x, y) => artistMenu(a, x, y) }))));
  if (r.albums.length) root.append(h('h3', null, 'Albums'), h('div', { class: 'grid' }, r.albums.map((a) => tile({ thumb: a.thumb, title: a.title, sub: a.artist, href: `#/album/${a.id}`, onMenu: (x, y) => albumMenu(a, x, y) }))));
  if (r.tracks.length) root.append(h('h3', null, 'Songs'), trackTable(r.tracks, { source: `Search: ${q}`, art: true }));
  return root;
}
