import { api } from '../api.js';
import { h, debounce } from '../ui.js';
import { tile, trackTable, albumMenu, artistMenu, go, selectButton } from '../components.js';

const TABS = [['artists', 'Artists'], ['albums', 'Albums'], ['playlists', 'Playlists'], ['songs', 'Songs']];
const LETTERS = ['#', ...'ABCDEFGHIJKLMNOPQRSTUVWXYZ'];
const CHUNK = 120;

/** The letter a name sorts under (leading "The " ignored, like Plex does). */
const letterOf = (s) => {
  const c = (s || '').replace(/^the\s+/i, '').trim().charAt(0).toUpperCase();
  return c >= 'A' && c <= 'Z' ? c : '#';
};

/** A-Z strip on the right edge. onJump(letter) is called on click or while dragging along it. */
function letterRail(available, onJump) {
  const rail = h('div', { class: 'rail' });
  const btns = {};
  for (const l of LETTERS) {
    btns[l] = h('button', { class: available.has(l) ? '' : 'off', tabindex: -1 }, l);
    rail.append(btns[l]);
  }
  const pick = (e) => {
    const el = document.elementFromPoint(e.clientX, e.clientY);
    const l = el && el.closest('.rail button')?.textContent;
    if (l && available.has(l)) onJump(l);
  };
  const main = document.getElementById('main');
  const place = () => { const r = main.getBoundingClientRect(); rail.style.right = Math.max(4, innerWidth - r.right + 2) + 'px'; };
  place();
  const ro = new ResizeObserver(() => { if (rail.isConnected) place(); else ro.disconnect(); });
  ro.observe(main);
  let down = false;
  rail.addEventListener('pointerdown', (e) => { down = true; rail.setPointerCapture(e.pointerId); pick(e); });
  rail.addEventListener('pointermove', (e) => { if (down) pick(e); });
  rail.addEventListener('pointerup', () => { down = false; });
  return rail;
}

/** Calls load() whenever the sentinel nears the bottom of the scrolling page. */
function endless(sentinel, load) {
  const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) load(); },
    { root: document.getElementById('main'), rootMargin: '900px' });
  io.observe(sentinel);
  return io;
}

export default async function ({ params: [tab] }) {
  const root = h('div');
  const filter = h('input', { type: 'search', placeholder: 'Filter this list', style: { maxWidth: '280px' } });
  root.append(h('h2', null, 'Library'),
    h('div', { class: 'row wrap', style: { marginBottom: '16px' } },
      h('div', { class: 'tabs', style: { margin: 0 } }, TABS.map(([k, label]) => h('button', { class: 'btn' + (k === tab ? ' sel' : ''), onclick: () => go('#/library/' + k) }, label))),
      tab === 'artists' || tab === 'albums' ? filter : null, tab !== 'playlists' ? selectButton() : null));
  const body = h('div'); root.append(body);
  let io = null;
  const stop = () => { if (io) io.disconnect(); io = null; };
  new MutationObserver(() => { if (!root.isConnected) stop(); }).observe(document.getElementById('main') || document.body, { childList: true });

  // artists and albums: the whole sorted list is here, drawn a screenful at a time
  const grid = (items, mk, key) => {
    stop();
    root.querySelector('.rail')?.remove();
    const q = filter.value.trim().toLowerCase();
    const list = q ? items.filter((x) => (x.name || x.title || '').toLowerCase().includes(q) || (x.artist || '').toLowerCase().includes(q)) : items;
    const g = h('div', { class: 'grid' });
    const sentinel = h('div', { style: { height: '1px' } });
    const first = new Map();
    list.forEach((x, i) => { const l = letterOf(key(x)); if (!first.has(l)) first.set(l, i); });
    let n = 0;
    const els = [];
    const more = (upTo) => {
      const end = Math.min(list.length, Math.max(n + CHUNK, upTo));
      for (; n < end; n++) { const el = mk(list[n]); els.push(el); g.append(el); }
    };
    more(0);
    body.replaceChildren(h('p', { class: 'muted small' }, `${list.length} items`), g, sentinel);
    io = endless(sentinel, () => { if (n < list.length) more(0); });
    if (!q && list.length > 60) {
      root.append(letterRail(new Set(first.keys()), (l) => {
        const idx = first.get(l);
        if (idx >= n) more(idx + 40); // draw down to it first
        els[idx]?.scrollIntoView({ block: 'start' });
      }));
    }
  };

  if (tab === 'artists') {
    const items = await api.artists();
    const draw = () => grid(items, (a) => tile({ thumb: a.thumb, title: a.name, round: true, href: `#/artist/${a.id}`, onMenu: (x, y) => artistMenu(a, x, y) }), (a) => a.name);
    filter.addEventListener('input', debounce(draw, 200)); draw();
  } else if (tab === 'albums') {
    const items = await api.albums();
    const draw = () => grid(items, (a) => tile({ thumb: a.thumb, title: a.title, sub: a.artist, href: `#/album/${a.id}`, onMenu: (x, y) => albumMenu(a, x, y) }), (a) => a.title);
    filter.addEventListener('input', debounce(draw, 200)); draw();
  } else if (tab === 'playlists') {
    const items = await api.playlists();
    body.replaceChildren(h('div', { class: 'grid' }, items.map((p) => tile({ thumb: p.thumb, title: p.title, sub: `${p.count} songs`, href: `#/playlist/${p.id}` }))));
  } else {
    // songs: too many to hold at once, so pages come from the server as you scroll, and the rail asks where a letter starts
    let offset = 0, loading = false, done = false, table = null, epoch = 0;
    const holder = h('div'); const sentinel = h('div', { style: { height: '1px' } });
    body.replaceChildren(holder, sentinel);
    const load = async () => {
      if (loading || done) return;
      loading = true;
      const mine = epoch;
      try {
        const page = await api.tracksPage(offset, 200);
        if (mine !== epoch) return;
        offset += 200;
        if (page.length < 200) done = true;
        const t = trackTable(page, { source: 'Songs', art: true });
        if (!table) { table = t; holder.replaceChildren(t); }
        else table.tBodies[0].append(...t.tBodies[0].rows);
      } finally { loading = false; }
    };
    const jumpTo = (start) => { epoch++; offset = start; done = false; table = null; loading = false; holder.replaceChildren(); load(); document.getElementById('main').scrollTop = 0; };
    io = endless(sentinel, load);
    api.letters('track').then((ls) => {
      const by = new Map(ls.map((x) => [x.letter, x.offset]));
      const avail = new Set([...by.keys()].map((l) => (l >= 'A' && l <= 'Z' ? l : '#')));
      root.append(letterRail(avail, (l) => jumpTo(by.get(l) ?? by.get('#') ?? 0)));
    }).catch(() => {});
    await load();
  }
  return root;
}
