import { api } from '../api.js';
import { iconLabel } from '../icons.js';
import { h } from '../ui.js';
import { trackTable, collage, shuffle } from '../components.js';
import * as P from '../player.js';

export default async function ({ params: [id] }) {
  const [tracks, lists] = await Promise.all([api.playlistTracks(id), api.playlists()]);
  const title = lists.find((p) => p.id === id)?.title || 'Playlist';
  return h('div', null,
    h('div', { class: 'hero' }, collage(tracks.map((t) => t.thumb)),
      h('div', null, h('div', { class: 'muted small' }, 'PLAYLIST'), h('h2', null, title), h('div', { class: 'muted' }, `${tracks.length} songs`),
        h('div', { class: 'row', style: { marginTop: '14px' } },
          h('button', { class: 'btn primary', onclick: () => P.playQueue(tracks, 0, title) }, iconLabel('play', 'Play')),
          h('button', { class: 'btn', onclick: () => P.playQueue(shuffle(tracks), 0, title) }, 'Shuffle')))),
    trackTable(tracks, { source: title, art: true }));
}
