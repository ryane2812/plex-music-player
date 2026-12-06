import { icon } from '../icons.js';
import { api } from '../api.js';
import { h, toast } from '../ui.js';
import { tile, collage, albumMenu, artImg } from '../components.js';
import * as P from '../player.js';
import { aiPanel } from './aiplaylist.js';

export default async function () {
  const root = h('div');
  root.append(h('h2', null, 'Home'));
  const mixBox = h('div', { class: 'grid' });
  const shuf = (tile({ art: h('div', { class: 'ph', style: { display: 'grid', placeItems: 'center' } }, icon('shuffle', 72)), title: 'Shuffle library', sub: 'A random mix of everything', onPlay: async () => { try { P.playQueue(await api.randomTracks(), 0, 'Shuffle library'); } catch (e) { toast(e.message, 'error'); } } })); const recentBox = h('div'); const playedBox = h('div');
  const forgot = tile({ art: h('div', { class: 'ph', style: { display: 'grid', placeItems: 'center' } }, icon('heart', 72)), title: 'Forgotten favorites', sub: 'Songs you loved but have not played in 6+ months',
    onPlay: async () => { try { toast('Finding songs…'); const r = await api.forgotten(); if (!r.tracks.length) { toast('No forgotten favorites yet. It needs songs you played a lot or liked, and not played for 6 months.'); return; } P.playQueue(r.tracks, 0, r.title); } catch (e) { toast(e.message, 'error'); } } });
  const top = h('div', { class: 'grid' }, shuf, mixBox, forgot);
  const aiBox = h('div');
  root.append(top, aiBox, playedBox, recentBox);
  aiPanel(true).then((p) => aiBox.append(p)).catch(() => {});

  api.mixLatest().then((r) => {
    if (!r.mix) return;
    const m = r.mix;
    mixBox.replaceWith(tile({ art: collage(m.tracks.map((t) => t.thumb)), title: 'Daily Mix', sub: `${m.tracks.length} songs · ${m.style}`, href: '#/mix' }));
  }).catch(() => {});

  if (P.state.recent.length) {
    playedBox.append(h('h3', null, 'Recently played'), h('div', { class: 'grid' },
      P.state.recent.slice(0, 12).map((t, i) => tile({ thumb: t.thumb, title: t.title, sub: t.artist, onPlay: () => P.playQueue(P.state.recent, i, 'Recently played') }))));
  }
  const albums = await api.recentAlbums();
  recentBox.append(h('h3', null, 'Recently added'), h('div', { class: 'grid' },
    albums.map((a) => tile({ thumb: a.thumb, title: a.title, sub: a.artist, href: `#/album/${a.id}`, onMenu: (x, y) => albumMenu(a, x, y) }))));
  return root;
}
