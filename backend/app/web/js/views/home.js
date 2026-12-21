import { icon } from '../icons.js';
import { api } from '../api.js';
import { h, toast } from '../ui.js';
import { tile, collage, albumMenu, artImg } from '../components.js';
import * as P from '../player.js';
import { aiPanel, getDays } from './aiplaylist.js';
import { ytCard } from '../ytcard.js';

let forgotCache = null;   // { t, r } so coming back to Home does not ask the server again straight away

export default async function () {
  const root = h('div');
  root.append(h('h2', null, 'Home'));
  let mixBox = h('div', { class: 'grid' });
  const shuf = (tile({ art: h('div', { class: 'ph', style: { display: 'grid', placeItems: 'center' } }, icon('shuffle', 72)), title: 'Shuffle library', sub: 'A random mix of everything', onPlay: async () => { try { P.playQueue(await api.randomTracks(), 0, 'Shuffle library'); } catch (e) { toast(e.message, 'error'); } } })); const recentBox = h('div'); const playedBox = h('div');
  const forgot = tile({ art: h('div', { class: 'ph', style: { display: 'grid', placeItems: 'center' } }, icon('heart', 72)), title: 'Forgotten favorites', sub: 'Songs you loved but have not played in 6+ months',
    onPlay: async () => { try { toast('Finding songs…'); const r = (forgotCache && Date.now() - forgotCache.t < 600000) ? forgotCache.r : await api.forgotten(); if (!r.tracks.length) { toast('No forgotten favorites yet. It needs songs you played a lot or liked, and not played for 6 months.'); return; } P.playQueue(r.tracks, 0, r.title); } catch (e) { toast(e.message, 'error'); } } });
  const aiBox = h('div', { style: { display: 'none' } });
  const aiTile = tile({ art: h('div', { class: 'ph', style: { display: 'grid', placeItems: 'center' } }, icon('wand', 72)), title: 'AI playlist', sub: 'Say what you want to hear',
    onPlay: () => { aiBox.style.display = aiBox.style.display === 'none' ? 'block' : 'none'; if (aiBox.style.display === 'block') aiBox.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } });
  const top = h('div', { class: 'grid' }, shuf, mixBox, forgot, aiTile);
  // make a new Daily Mix right here: pick the style, press Generate
  const mixStatus = h('span', { class: 'muted small' });
  const mixChips = h('div', { class: 'chips', style: { alignItems: 'center' } });
  let mixStyle = 'balanced', mixBusy = false;
  const drawMixChips = () => mixChips.replaceChildren(h('b', { style: { marginRight: '8px' } }, 'New Daily Mix'),
    ...['familiar', 'balanced', 'exploratory'].map((st) => h('button', { class: 'btn' + (st === mixStyle ? ' sel' : ''), disabled: mixBusy, onclick: () => { mixStyle = st; drawMixChips(); } }, st[0].toUpperCase() + st.slice(1))),
    h('button', { class: 'btn primary', disabled: mixBusy, onclick: generateMix }, mixBusy ? 'Working…' : 'Generate'), mixStatus);
  const drawMixTile = (m) => mixBox.replaceWith((mixBox = tile({ art: collage(m.tracks.map((t) => t.thumb)), title: 'Daily Mix', sub: `${m.tracks.length} songs · ${m.style}`, href: '#/mix' })));
  async function generateMix() {
    mixBusy = true; drawMixChips(); mixStatus.textContent = 'Generating. This takes a minute or two.';
    try {
      await api.setMixSettings({ style: mixStyle });
      await api.mixGenerate();
      for (let i = 0; i < 90 && root.isConnected; i++) {
        await new Promise((r) => setTimeout(r, 4000));
        const r = await api.mixLatest();
        if (r.generating) continue;
        if (r.error) { mixStatus.textContent = `Failed: ${r.error}`; toast(r.error, 'error'); }
        else if (r.mix) { drawMixTile(r.mix); mixStatus.textContent = 'New mix ready.'; toast('New Daily Mix ready'); }
        break;
      }
    } catch (e) { mixStatus.textContent = e.message; toast(e.message, 'error'); }
    mixBusy = false; drawMixChips();
  }
  api.mixSettings().then((st) => { if (st?.style) { mixStyle = st.style; drawMixChips(); } }).catch(() => {});
  drawMixChips();
  const newBox = h('div', { style: { marginTop: '18px' } }); const ytBox = h('div');
  root.append(top, mixChips, aiBox, newBox, ytBox, playedBox, recentBox);
  drawNewReleases(newBox, root);
  drawYtShelves(ytBox);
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

  // playlists kept "for the day" sit in the top row until midnight
  let dayEls = [], attached = false;
  const drawDay = async () => {
    if (root.isConnected) attached = true;
    else if (attached) { window.removeEventListener('aidaychange', drawDay); return; }
    const list = await getDays();
    dayEls.forEach((el) => el.remove());
    dayEls = list.map((d) => tile({ art: collage(d.tracks.map((t) => t.thumb)), title: d.title, sub: `${d.tracks.length} songs · saved for today`, onPlay: () => P.playQueue(d.tracks, 0, d.title) }));
    top.append(...dayEls);
  };
  window.addEventListener('aidaychange', drawDay);
  drawDay();

  api.mixLatest().then((r) => {
    if (!r.mix) return;
    const m = r.mix;
    drawMixTile(m);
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

// ---- new releases: from your own artists (Prex's nightly check) and YouTube Music's own shelves ----

const FILTERS = [['all', 'All'], ['album', 'Albums & EPs'], ['single', 'Singles']];
const loadFilter = () => { try { return localStorage.getItem('pmp_new_filter') || 'all'; } catch { return 'all'; } };
const saveFilter = (f) => { try { localStorage.setItem('pmp_new_filter', f); } catch { /* private mode */ } };

// a grid that shows two full rows (however wide the window is) and a "Show all" button for the rest
function cappedGrid(box, items, make) {
  const grid = h('div', { class: 'ygrid' }, ...items.map(make));
  const more = h('button', { class: 'btn small' });
  let open = false;
  const fit = () => {
    const cols = Math.max(1, getComputedStyle(grid).gridTemplateColumns.split(' ').filter(Boolean).length);
    const cap = cols * 2;
    [...grid.children].forEach((c, i) => { c.style.display = open || i < cap ? '' : 'none'; });
    more.textContent = open ? 'Show less' : `Show all ${grid.children.length}`;
    more.style.display = grid.children.length > cap ? '' : 'none';
  };
  more.onclick = () => { open = !open; fit(); };
  box.append(grid, h('div', { class: 'row' }, more));
  new ResizeObserver(fit).observe(grid);
  fit();
}

async function drawNewReleases(box) {
  let r;
  try { r = await api.ytmNewHome(); } catch { return; }      // no YouTube or no server: Home just leaves the row out
  if (!r.connected) return;
  let items = r.items, filter = loadFilter();
  const draw = () => {
    const shown = items.filter((it) => filter === 'all' || it.group === filter);
    const count = (f) => items.filter((it) => f === 'all' || it.group === f).length;
    const chips = h('div', { class: 'chips', style: { alignItems: 'center' } }, h('h3', { style: { margin: '0 8px 0 0' } }, 'New from your artists'),
      ...(items.length ? FILTERS.map(([k, label]) => h('button', { class: 'btn small' + (k === filter ? ' sel' : ''), onclick: () => { filter = k; saveFilter(k); draw(); } }, `${label} ${count(k)}`)) : []),
      h('a', { class: 'btn small', href: '#/discover', title: "Discover has the full list of this year's releases you don't have" }, 'All of this year'));
    box.replaceChildren(chips);
    if (!items.length) {
      box.append(h('p', { class: 'muted small' }, r.status.checked_any
        ? 'Nothing new from your artists since the last check. Prex checks every night at about 1 AM.'
        : 'Prex checks every artist in your library for new releases each night at about 1 AM. The first check records what they already have, so new releases show here from the night after.'));
      return;
    }
    if (!shown.length) { box.append(h('p', { class: 'muted small' }, 'Nothing of this kind right now.')); return; }
    cappedGrid(box, shown, (it) => ytCard(it, {
      onHide: () => { items = items.filter((x) => x.browse_id !== it.browse_id); draw(); },
      onUnwatch: () => { items = items.filter((x) => x.artist !== it.artist); draw(); },
    }));
  };
  draw();
}

async function drawYtShelves(box) {
  let r;
  try { r = await api.ytmHomeShelves(); } catch { return; }   // YouTube trouble never breaks Home
  for (const sh of r.shelves || []) {
    const part = h('div', null, h('h3', null, sh.title));
    box.append(part);
    cappedGrid(part, sh.items, (it) => ytCard(it));
  }
}
