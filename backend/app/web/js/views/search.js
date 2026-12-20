import { api } from '../api.js';
import { h } from '../ui.js';
import { glyph, icon } from '../icons.js';
import { tile, trackTable, albumMenu, artistMenu } from '../components.js';
import { aiCard, playAiSearch } from '../aicard.js';
import * as P from '../player.js';

const KIND_TEXT = { artist_friends: 'Radio: the artist plus the artists they work with', like: 'Radio: songs that sound like it',
  mood: 'Radio: songs with that mood', history: 'Radio: from your listening history' };

/** "Play as AI search" row: shown above the results when the text reads like a request. */
function aiRow(q, kind) {
  const row = h('div', { class: 'card airow', role: 'button', tabindex: '0', title: 'Play as an AI search radio (Enter)' },
    glyph('wand', 24),
    h('div', { class: 'grow' }, h('b', null, `Play as AI search: "${q}"`), h('div', { class: 'muted small' }, KIND_TEXT[kind] || 'Radio built from your library')),
    icon('play', 36));
  const go = async () => { row.classList.add('busy'); await playAiSearch(q); row.classList.remove('busy'); };
  row.onclick = go;
  row.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } };
  return row;
}

export default async function ({ params: [q] }) {
  const input = document.getElementById('q');
  if (input && input.value !== q) input.value = q;
  const [r, hint] = await Promise.all([api.search(q), api.aiHint(q).catch(() => ({ ai: false }))]);
  const root = h('div', null, h('h2', null, `Results for "${q}"`));
  const cardBox = h('div');
  const paintCard = () => cardBox.replaceChildren(...[aiCard()].filter(Boolean));
  P.on('ai', paintCard);
  const obs = new MutationObserver(() => { if (!root.isConnected) { P.off('ai', paintCard); obs.disconnect(); } });
  setTimeout(() => obs.observe(document.body, { childList: true, subtree: true }), 0);
  if (hint.ai) {
    root.append(aiRow(q, hint.kind));
  }
  paintCard();
  root.append(cardBox);
  if (!r.artists.length && !r.albums.length && !r.tracks.length) root.append(h('p', { class: 'muted' }, 'Nothing found.'));
  if (r.artists.length) root.append(h('h3', null, 'Artists'), h('div', { class: 'grid' }, r.artists.map((a) => tile({ thumb: a.thumb, title: a.name, round: true, href: `#/artist/${a.id}`, onMenu: (x, y) => artistMenu(a, x, y) }))));
  if (r.albums.length) root.append(h('h3', null, 'Albums'), h('div', { class: 'grid' }, r.albums.map((a) => tile({ thumb: a.thumb, title: a.title, sub: a.artist, href: `#/album/${a.id}`, onMenu: (x, y) => albumMenu(a, x, y) }))));
  if (r.tracks.length) root.append(h('h3', null, 'Songs'), trackTable(r.tracks, { source: `Search: ${q}`, art: true }));
  return root;
}
