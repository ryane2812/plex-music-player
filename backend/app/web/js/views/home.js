import { icon } from '../icons.js';
import { api } from '../api.js';
import { h, toast } from '../ui.js';
import { tile, collage, albumMenu, artImg } from '../components.js';
import * as P from '../player.js';
import { aiPanel, getDay } from './aiplaylist.js';

let forgotCache = null;   // { t, r } so coming back to Home does not ask the server again straight away

export default async function () {
  const root = h('div');
  root.append(h('h2', null, 'Home'));
  const mixBox = h('div', { class: 'grid' });
  const shuf = (tile({ art: h('div', { class: 'ph', style: { display: 'grid', placeItems: 'center' } }, icon('shuffle', 72)), title: 'Shuffle library', sub: 'A random mix of everything', onPlay: async () => { try { P.playQueue(await api.randomTracks(), 0, 'Shuffle library'); } catch (e) { toast(e.message, 'error'); } } })); const recentBox = h('div'); const playedBox = h('div');
  const forgot = tile({ art: h('div', { class: 'ph', style: { display: 'grid', placeItems: 'center' } }, icon('heart', 72)), title: 'Forgotten favorites', sub: 'Songs you loved but have not played in 6+ months',
    onPlay: async () => { try { toast('Finding songs…'); const r = (forgotCache && Date.now() - forgotCache.t < 600000) ? forgotCache.r : await api.forgotten(); if (!r.tracks.length) { toast('No forgotten favorites yet. It needs songs you played a lot or liked, and not played for 6 months.'); return; } P.playQueue(r.tracks, 0, r.title); } catch (e) { toast(e.message, 'error'); } } });
  const aiBox = h('div', { style: { display: 'none' } });
  const aiTile = tile({ art: h('div', { class: 'ph', style: { display: 'grid', placeItems: 'center' } }, icon('wand', 72)), title: 'AI playlist', sub: 'Say what you want to hear',
    onPlay: () => { aiBox.style.display = aiBox.style.display === 'none' ? 'block' : 'none'; if (aiBox.style.display === 'block') aiBox.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } });
  const top = h('div', { class: 'grid' }, shuf, mixBox, forgot, aiTile);
  root.append(top, aiBox, playedBox, recentBox);
  aiPanel(true).then((p) => { aiBox.append(p); if (p.dataset.open) aiBox.style.display = 'block'; }).catch(() => {});

  // covers on the Forgotten favorites tile
  (async () => {
    try {
      const r = (forgotCache && Date.now() - forgotCache.t < 600000) ? forgotCache.r : await api.forgotten();
      forgotCache = { t: Date.now(), r };
      const thumbs = (r.tracks || []).map((t) => t.thumb).filter(Boolean);
      if (thumbs.length) forgot.firstChild.replaceWith(collage(thumbs));
    } catch (e) { /* the tile still works without covers */ }
  })();

  // a playlist kept "for the day" sits in the top row until midnight
  let dayEl = null;
  const drawDay = () => {
    if (!root.isConnected && dayEl) { window.removeEventListener('aidaychange', drawDay); return; }
    dayEl?.remove(); dayEl = null;
    const d = getDay();
    if (!d) return;
    dayEl = tile({ art: collage(d.tracks.map((t) => t.thumb)), title: d.title, sub: `${d.tracks.length} songs · saved for today`, onPlay: () => P.playQueue(d.tracks, 0, d.title) });
    top.append(dayEl);
  };
  window.addEventListener('aidaychange', drawDay);
  drawDay();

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
