import { icon, iconLabel } from '../icons.js';
import { api } from '../api.js';
import { h, toast } from '../ui.js';
import { tile, collage, albumMenu, artImg } from '../components.js';
import * as P from '../player.js';
import { aiPanel, getDays } from './aiplaylist.js';
import { ytCard } from '../ytcard.js';

let forgotCache = null;   // { t, r } so coming back to Home does not ask the server again straight away

export default async function () {
  const root = h('div');
  const customize = h('button', { class: 'btn small', title: 'Change the order of the sections on Home, or hide some' }, iconLabel('edit', 'Customize Home', 18));
  const editBox = h('div');
  root.append(h('div', { class: 'row' }, h('h2', { class: 'grow' }, 'Home'), customize), editBox);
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
  const newBox = h('div'); const ytNewBox = h('div'); const ytAlbumsBox = h('div');
  const sec = (...kids) => h('div', { style: { marginBottom: '22px' } }, ...kids);
  const sections = {
    tiles: { label: 'Play tiles (Shuffle, Daily Mix, Forgotten favorites, AI playlist)', el: sec(top, aiBox) },
    dailymix: { label: 'New Daily Mix', el: sec(mixChips) },
    newartists: { label: 'New from your artists', el: sec(newBox) },
    ytnew: { label: 'New releases (YouTube Music)', el: sec(ytNewBox) },
    ytalbums: { label: 'Albums for you (YouTube Music)', el: sec(ytAlbumsBox) },
    played: { label: 'Recently played', el: sec(playedBox) },
    added: { label: 'Recently added', el: sec(recentBox) },
  };
  const body = h('div');
  root.append(body);

  // what is on the page loads first; YouTube's shelves start once that is in (or after 2.5 s at most)
  let mainDone;
  const mainReady = new Promise((res) => { mainDone = res; setTimeout(res, 2500); });
  const loaded = new Set();
  const load = (k) => {
    if (loaded.has(k)) return;
    loaded.add(k);
    if (k === 'newartists') drawNewReleases(newBox);
    if (k === 'ytnew' || k === 'ytalbums') {
      loaded.add('ytnew'); loaded.add('ytalbums');
      const wait = (box, title) => box.replaceChildren(h('h3', null, title), h('p', { class: 'muted small' }, 'Loading from YouTube Music…'));
      wait(ytNewBox, 'New releases'); wait(ytAlbumsBox, 'Albums for you');
      mainReady.then(() => drawYtShelves({ new_releases: ytNewBox, albums_for_you: ytAlbumsBox }));
    }
  };
  let layout = cachedLayout();
  const arrange = () => {
    const shown = layout.order.filter((k) => sections[k] && !layout.hidden.includes(k));
    body.replaceChildren(...shown.map((k) => sections[k].el));
    shown.forEach(load);
  };
  arrange();
  api.homeLayout().then((l) => { if (JSON.stringify(l.order) !== JSON.stringify(layout.order) || JSON.stringify(l.hidden) !== JSON.stringify(layout.hidden)) { layout = l; arrange(); } saveCachedLayout(l); }).catch(() => {});
  customize.onclick = () => { if (editBox.childElementCount) { editBox.replaceChildren(); return; } editHome(editBox, sections, () => layout, (l) => { layout = l; saveCachedLayout(l); arrange(); }); };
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
  // Recently added fills in when it arrives; the page does not wait for it
  api.recentAlbums().then((albums) => {
    recentBox.append(h('h3', null, 'Recently added'), h('div', { class: 'grid' },
      albums.map((a) => tile({ thumb: a.thumb, title: a.title, sub: a.artist, href: `#/album/${a.id}`, onMenu: (x, y) => albumMenu(a, x, y) }))));
  }).catch((e) => recentBox.append(h('p', { class: 'muted small' }, `Recently added could not load: ${e.message}`))).finally(mainDone);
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

async function drawYtShelves(boxes) {
  let r;
  try { r = await api.ytmHomeShelves(); } catch { r = { shelves: [] }; }   // YouTube trouble never breaks Home
  for (const [key, box] of Object.entries(boxes)) {
    const sh = (r.shelves || []).find((x) => x.key === key);
    box.replaceChildren();
    if (!sh) continue;                       // not connected, or YouTube did not send this shelf today
    box.append(h('h3', null, sh.title));
    cappedGrid(box, sh.items, (it) => ytCard(it));
  }
}

// ---- Customize Home: the order of the sections and which are shown, saved on the server ----

const DEFAULT_LAYOUT = { order: ['tiles', 'dailymix', 'newartists', 'ytnew', 'ytalbums', 'played', 'added'], hidden: [] };
function cachedLayout() {
  try {
    const l = JSON.parse(localStorage.getItem('pmp_home_layout') || 'null');
    if (l && Array.isArray(l.order) && Array.isArray(l.hidden)) return { order: [...l.order, ...DEFAULT_LAYOUT.order.filter((k) => !l.order.includes(k))], hidden: l.hidden };
  } catch { /* fall through */ }
  return { ...DEFAULT_LAYOUT };
}
const saveCachedLayout = (l) => { try { localStorage.setItem('pmp_home_layout', JSON.stringify({ order: l.order, hidden: l.hidden })); } catch { /* private mode */ } };

function editHome(box, sections, getLayout, apply) {
  let drag = -1, saveTimer = null;
  const save = (l) => {
    apply(l);
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => api.setHomeLayout(l.order, l.hidden).catch((e) => toast(e.message, 'error')), 400);
  };
  const move = (from, to) => {
    const l = getLayout(), order = [...l.order];
    if (to < 0 || to >= order.length || from === to) return;
    const [k] = order.splice(from, 1); order.splice(to, 0, k);
    save({ ...l, order }); draw();
  };
  const draw = () => {
    const l = getLayout();
    const list = h('div', { class: 'stack', style: { gap: '2px' } }, ...l.order.map((k, i) => {
      const shown = !l.hidden.includes(k);
      const row = h('div', { class: 'qitem', draggable: 'true', title: 'Drag to move',
        ondragstart: (e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(i)); drag = i; e.currentTarget.classList.add('dragging'); },
        ondragend: () => { drag = -1; list.querySelectorAll('.dragging,.dropabove,.dropbelow').forEach((x) => x.classList.remove('dragging', 'dropabove', 'dropbelow')); },
        ondragover: (e) => {
          if (drag < 0) return;
          e.preventDefault(); e.dataTransfer.dropEffect = 'move';
          const r = e.currentTarget.getBoundingClientRect(), below = e.clientY > r.top + r.height / 2;
          list.querySelectorAll('.dropabove,.dropbelow').forEach((x) => x.classList.remove('dropabove', 'dropbelow'));
          e.currentTarget.classList.add(below ? 'dropbelow' : 'dropabove');
        },
        ondrop: (e) => {
          e.preventDefault();
          const r = e.currentTarget.getBoundingClientRect(), below = e.clientY > r.top + r.height / 2;
          let to = i + (below ? 1 : 0);
          if (drag < to) to--;
          const from = drag; drag = -1;
          move(from, to);
        } },
      icon('list', 22),
      h('span', { class: 'grow', style: { opacity: shown ? '1' : '.5' } }, sections[k].label),
      h('label', { class: 'row small', style: { gap: '6px', cursor: 'pointer' }, title: shown ? 'Untick to hide this section' : 'Tick to show this section' },
        h('input', { type: 'checkbox', checked: shown, onchange: (e) => { const hidden = e.target.checked ? l.hidden.filter((x) => x !== k) : [...l.hidden, k]; save({ ...l, hidden }); draw(); } }), 'Show'),
      h('button', { class: 'btn small', disabled: i === 0, onclick: () => move(i, i - 1) }, 'Up'),
      h('button', { class: 'btn small', disabled: i === l.order.length - 1, onclick: () => move(i, i + 1) }, 'Down'));
      return row;
    }));
    box.replaceChildren(h('div', { class: 'card stack', style: { marginBottom: '18px' } },
      h('div', { class: 'row' }, h('b', { class: 'grow' }, 'Customize Home'), h('span', { class: 'muted small' }, 'Drag a section, or use Up and Down. Untick Show to hide it. Saved for every browser.')),
      list,
      h('div', { class: 'row' },
        h('button', { class: 'btn', onclick: async () => { try { const d = await api.resetHomeLayout(); apply(d); draw(); toast('Home is back to the original order'); } catch (e) { toast(e.message, 'error'); } } }, 'Reset to original'),
        h('button', { class: 'btn primary', onclick: () => box.replaceChildren() }, 'Done'))));
  };
  draw();
}
