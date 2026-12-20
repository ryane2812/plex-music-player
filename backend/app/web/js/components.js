import { api, artUrl } from './api.js';
import { h, fmtTime, openMenu, confirmDialog, inputDialog, toast } from './ui.js';
import * as P from './player.js';
import { sel, toggle, isPicked, onSelect } from './selection.js';
import { icon, iconLabel } from './icons.js';

export const go = (hash) => { location.hash = hash; };

export function artImg(thumb, size, cls = 'art', px) {
  const u = artUrl(thumb, size);
  const img = h('img', { class: cls, loading: 'lazy', alt: '' });
  if (u) img.src = u;
  if (px) { img.style.width = px + 'px'; img.style.height = px + 'px'; }
  return img;
}

export function collage(thumbs) {
  const uniq = [...new Set(thumbs.filter(Boolean))].slice(0, 4);
  if (uniq.length < 4) return h('div', { class: 'collage', style: { gridTemplateColumns: '1fr' } }, uniq[0] ? artImg(uniq[0], 300, '') : null);
  return h('div', { class: 'collage' }, uniq.map((t) => artImg(t, 200, '')));
}

export function tile({ thumb, title, sub, href, round, onMenu, onPlay, art }) {
  const m = href && href.match(/^#\/(album|artist)\/(\d+)$/); // albums and artists get their ranking icon
  const el = h('div', { class: 'tile' + (round ? ' round' : ''), onclick: () => {
    if (sel.active && m) { toggle(m[1], m[2], title); return; } // picking items to edit together
    return onPlay ? onPlay() : href && go(href);
  } },
    art || artImg(thumb, 300), h('div', { class: 't ellipsis' }, m ? groupBadge(m[1], m[2]) : null, title), sub ? h('div', { class: 's ellipsis' }, sub) : null);
  if (onMenu) el.addEventListener('contextmenu', (e) => { e.preventDefault(); onMenu(e.clientX, e.clientY); });
  if (m) {
    const paint = () => el.classList.toggle('picked', isPicked(m[1], m[2]));
    paint();
    const off = onSelect(() => { if (el.isConnected) paint(); else off(); });
  }
  return el;
}

// ---- the ranking icon next to a song ----
const badges = new Map(); // track id -> Set of elements
export function rankBadge(id) {
  const el = h('span', { class: 'rank' });
  if (!badges.has(id)) badges.set(id, new Set());
  badges.get(id).add(el);
  paintBadge(id, el);
  return el;
}
function paintBadge(id, el) {
  const r = P.state.ranks.get(id);
  if (r && (r.plays > 0 || r.manual)) { el.replaceChildren(icon(r.tier, 22)); el.className = 'rank' + (r.manual ? '' : ' faded'); el.title = r.manual ? 'Set by you' : 'Suggested from your plays'; }
  else el.textContent = '';
}
P.on('ranks', () => {
  for (const [id, set] of badges) {
    for (const el of set) { if (!el.isConnected) set.delete(el); else paintBadge(id, el); }
    if (!set.size) badges.delete(id);
  }
});

// ---- the ranking icon for an album or artist (from all its songs' plays) ----
const gcache = new Map(); // "album:12" -> { r, at }
const gqueue = { album: new Map(), artist: new Map() };
let gtimer = null;
function paintGroup(el, r) {
  const ex = r && r.explicit > 0 ? icon('needsexplicit', 22) : null;
  if (r && r.plays > 0) { el.replaceChildren(...[ex, icon(r.tier, 22)].filter(Boolean)); el.className = 'rank faded'; el.title = (ex ? `${r.explicit} song(s) need the explicit version. ` : '') + 'Ranking suggested from your plays'; }
  else if (ex) { el.replaceChildren(ex); el.className = 'rank'; el.title = `${r.explicit} song(s) here need the explicit version`; }
  else el.textContent = '';
}
export function groupBadge(kind, id) {
  const el = h('span', { class: 'rank' });
  const hit = gcache.get(kind + ':' + id);
  if (hit && Date.now() - hit.at < 60000) { paintGroup(el, hit.r); return el; }
  if (!gqueue[kind].has(id)) gqueue[kind].set(id, new Set());
  gqueue[kind].get(id).add(el);
  clearTimeout(gtimer);
  gtimer = setTimeout(flushGroups, 60);
  return el;
}
async function flushGroups() {
  for (const kind of ['album', 'artist']) {
    const q = gqueue[kind]; if (!q.size) continue;
    gqueue[kind] = new Map();
    const ids = [...q.keys()];
    for (let i = 0; i < ids.length; i += 500) {
      try {
        const r = await api.groupRanks(kind, ids.slice(i, i + 500));
        for (const [id, v] of Object.entries(r)) { gcache.set(kind + ':' + id, { r: v, at: Date.now() }); for (const el of q.get(id) || []) paintGroup(el, v); }
      } catch { /* optional */ }
    }
  }
}

// ---- menus ----
export async function artistTracks(artistId) {
  const albums = await api.artistAlbums(artistId);
  const out = [];
  for (const a of albums) out.push(...(await api.albumTracks(a.id)));
  return out;
}

/** Menu action: start radio from a seed. */
function radio(kind, id) {
  return async () => { try { toast('Starting radio…'); await P.startRadio(kind, id); } catch (e) { toast(e.message, 'error'); } };
}

// ---- favourite actions: starred in the three-dot menu, shown as buttons under the play button in the full player ----
const PIN_KEY = 'pmp_pins';
export const getPins = () => { try { return JSON.parse(localStorage.getItem(PIN_KEY) || '[]'); } catch { return []; } };
function setPin(key, on) {
  const p = getPins().filter((k) => k !== key);
  if (on) p.push(key);
  try { localStorage.setItem(PIN_KEY, JSON.stringify(p)); } catch { /* private mode */ }
  dispatchEvent(new Event('pinschange'));
}

/** Every action for a song: {key, short, label, run, nav?, danger?}. Dividers are the string '-'. */
function trackActions(t, afterChange, creditArtist) {
  const m = P.state.ranks.get(t.id)?.manual;
  const items = [
    { key: 'play', short: 'Play', ic: 'play', label: 'Play now', run: () => P.playQueue([t], 0, 'Song') },
    { key: 'next', short: 'Play next', ic: 'playnext', label: 'Play next', run: () => P.playNext([t]) },
    { key: 'queue', short: 'Add to queue', ic: 'queueadd', label: 'Add to queue', run: () => P.addToQueue([t]) },
    { key: 'radio', short: 'Radio', ic: 'radio', label: 'Start radio from this song', run: radio('track', t.id) },
    '-',
    { ic: 'heart', label: m === 'like' ? 'Remove "Really like"' : 'Really like', run: () => P.setLike(t.id, 'like') },
    { ic: 'block', label: m === 'never' ? 'Remove "Never again"' : 'Never again', run: () => P.setLike(t.id, 'never') },
    { key: 'explicit', short: 'Needs explicit', ic: 'needsexplicit', label: 'Needs explicit version', run: () => flag(t, 'explicit') },
    { key: 'removal', short: 'Flag for removal', ic: 'flag', label: 'Flag for removal', run: () => flag(t, 'removal') },
    { key: 'broken', short: 'Flag broken', ic: 'broken', label: 'Flag as broken file', run: () => flag(t, 'broken') },
    { key: 'moods', short: 'Moods', ic: 'list', label: 'Moods (for AI search)…', run: () => import('./mooddialog.js').then((m) => m.moodDialog(t)) },
    '-',
  ];
  if (t.artist_id && t.artist) items.push({ key: 'artist', short: 'Go to artist', nav: true, ic: 'artist', label: `Go to artist  ·  ${t.artist}`, run: () => go(`#/artist/${t.artist_id}`) });
  if (t.album_id && t.album) items.push({ key: 'album', short: 'Go to album', nav: true, ic: 'album', label: `Go to album  ·  ${t.album}`, run: () => go(`#/album/${t.album_id}`) });
  items.push('-', { key: 'credit', short: 'Also credit to…', ic: 'addartist', label: 'Also credit to another artist…', run: () => creditTo('song', t.id, t.title) });
  if (creditArtist) items.push({ ic: 'removeartist', label: 'Remove from this artist\'s features', run: async () => {
    try { await api.creditOverride('song', t.id, creditArtist, 'remove'); toast('Removed. It will not show under this artist.'); afterChange?.(); } catch (e) { toast(e.message, 'error'); }
  } });
  items.push('-',
    { key: 'tags', short: 'Edit tags', nav: true, ic: 'edit', label: 'Edit tags and cover', run: () => go(`#/tags/${t.id}`) },
    { key: 'trim', short: 'Trim', nav: true, ic: 'trim', label: 'Trim / cut skits', run: () => go(`#/trim/${t.id}`) },
    { key: 'delete', short: 'Delete file', danger: true, ic: 'trash', label: 'Delete file', run: async () => {
      if (!(await confirmDialog('Move to trash', `Move "${t.title}" to the cleanup trash? You can restore it from the trash.`, 'Move to trash'))) return;
      try { const r = await api.deleteFiles([t.id]); toast(`Moved ${r.moved} file(s) to the trash. Plex is rescanning.`); afterChange?.(); } catch (e) { toast(e.message, 'error'); }
    } });
  return items;
}

/** The starred actions as buttons for this song. onNav runs first for actions that leave the page. */
export function pinnedButtons(t, onNav = () => {}) {
  const pins = getPins();
  return trackActions(t, undefined, null).filter((it) => it !== '-' && it.key && pins.includes(it.key))
    .sort((x, y) => pins.indexOf(x.key) - pins.indexOf(y.key))
    .map((it) => h('button', { class: 'btn ' + (it.danger ? 'danger' : 'pin'), title: it.label, onclick: () => { if (it.nav) onNav(); it.run(); } }, iconLabel(it.ic, it.short, 24, it.danger)));
}

export function trackMenu(t, x, y, afterChange, above = false, creditArtist = null) {
  const pins = getPins();
  const items = trackActions(t, afterChange, creditArtist).map((it) => (it !== '-' && it.key ? { ...it, pinned: pins.includes(it.key), onPin: (on) => setPin(it.key, on) } : it));
  openMenu(x, y, items, above);
}
// show a song or album under another artist too (fixes a missed feature or shared album by hand)
async function creditTo(kind, id, title) {
  const names = (await api.artists().catch(() => [])).map((a) => a.name);
  const name = await inputDialog('Also show under another artist', `Type the artist who should also list "${title}". It stays filed where it is.`, names, 'Add');
  if (!name) return;
  const a = (await api.artists()).find((x) => x.name.toLowerCase() === name.toLowerCase());
  if (!a) { toast(`No artist named "${name}" in your library`, 'error'); return; }
  try { await api.creditOverride(kind, id, a.id, 'add'); toast(`Now also shown under ${a.name}.`); } catch (e) { toast(e.message, 'error'); }
}
async function flag(t, f) {
  try { await api.setFlag(t.id, f); flagged.set(String(t.id), f); paintFlags(); toast('Flagged'); } catch (e) { toast(e.message, 'error'); }
}

export function albumMenu(a, x, y, creditArtist = null, afterChange) {
  const tracks = () => api.albumTracks(a.id);
  const run = (fn) => async () => { try { fn(await tracks()); } catch (e) { toast(e.message, 'error'); } };
  const items = [
    { ic: 'play', label: 'Play', run: run((t) => P.playQueue(t, 0, a.title)) },
    { ic: 'shuffle', label: 'Shuffle', run: run((t) => P.playQueue(shuffle(t), 0, a.title)) },
    { ic: 'playnext', label: 'Play next', run: run((t) => P.playNext(t)) },
    { ic: 'queueadd', label: 'Add to queue', run: run((t) => P.addToQueue(t)) },
    { ic: 'radio', label: 'Start radio from this album', run: radio('album', a.id) },
    '-',
  ];
  if (a.artist_id && a.artist) items.push({ ic: 'artist', label: `Go to artist  ·  ${a.artist}`, run: () => go(`#/artist/${a.artist_id}`) });
  items.push({ ic: 'album', label: 'Open album', run: () => go(`#/album/${a.id}`) }, { ic: 'rename', label: 'Rename files…', run: () => go(`#/rename/album/${a.id}`) },
    { ic: 'addartist', label: 'Also show under another artist…', run: () => creditTo('album', a.id, a.title) });
  if (creditArtist) items.push({ ic: 'removeartist', label: 'Remove from this artist\'s page', run: async () => {
    try { await api.creditOverride('album', a.id, creditArtist, 'remove'); toast('Removed from this artist.'); afterChange?.(); } catch (e) { toast(e.message, 'error'); }
  } });
  openMenu(x, y, items);
}

export function artistMenu(a, x, y) {
  const run = (fn) => async () => { try { fn(await artistTracks(a.id)); } catch (e) { toast(e.message, 'error'); } };
  openMenu(x, y, [
    { ic: 'play', label: 'Play all', run: run((t) => P.playQueue(t, 0, a.name)) },
    { ic: 'shuffle', label: 'Shuffle', run: async () => { try { P.playQueue((await api.artistShuffle(a.id)).tracks, 0, a.name); } catch (e) { toast(e.message, 'error'); } } },
    { ic: 'radio', label: 'Start radio from this artist', run: radio('artist', a.id) },
    '-',
    { ic: 'artist', label: 'Open artist', run: () => go(`#/artist/${a.id}`) },
    { ic: 'rename', label: 'Rename files…', run: () => go(`#/rename/artist/${a.id}`) },
    { ic: 'addartist', label: 'Merge into another artist…', run: async () => {
      try {
        const all = await api.artists();
        const name = await inputDialog('Merge into another artist', `Type the artist that "${a.name}" should become. You will see every song before anything changes.`,
          all.filter((x) => x.id !== a.id).map((x) => x.name), 'Preview merge');
        if (!name) return;
        const to = all.find((x) => x.name.toLowerCase() === name.toLowerCase() && x.id !== a.id);
        if (!to) { toast(`"${name}" is not an artist in your library`, 'error'); return; }
        go(`#/merge/${to.id},${a.id}`);
      } catch (e) { toast(e.message, 'error'); }
    } },
  ]);
}

export function shuffle(list) {
  const a = list.slice();
  for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; }
  return a;
}

// ---- the mark next to songs flagged "needs explicit version" ----
const flagged = new Map();   // track id -> flag
const knownExplicit = new Set();   // songs whose file says explicit
const flagMarks = new Set(); // the little spans on screen
export const flagSpan = (id) => { const el = h('span', { class: 'flagmark' }); el.dataset.id = id; flagMarks.add(el); paintFlag(el); return el; };
function paintFlag(el) {
  const f = flagged.get(String(el.dataset.id));
  const e = knownExplicit.has(String(el.dataset.id));
  el.replaceChildren(...(f === 'explicit' ? [icon('needsexplicit', 18)] : e ? [icon('explicit', 18)] : []));
  el.title = f === 'explicit' ? 'Flagged: needs explicit version' : (e ? 'Explicit' : '');
}
function paintFlags() { for (const el of flagMarks) { if (!el.isConnected) flagMarks.delete(el); else paintFlag(el); } }
export async function loadFlags() { try { const r = await api.flags(); flagged.clear(); for (const x of r) flagged.set(String(x.track_id), x.flag); paintFlags(); } catch { /* flags are optional */ }
  try { const k = await api.explicitKnown(); knownExplicit.clear(); for (const i of k.ids) knownExplicit.add(String(i)); paintFlags(); } catch { /* optional */ } }

// ---- song table ----
export function trackTable(tracks, { source = '', art = false, album = true, afterChange, creditArtist = null } = {}) {
  let sortKey = null, dir = 1;   // click a heading: up, then down, then back to the original order
  const keyOf = { title: (t) => String(t.title || '').toLowerCase(), artist: (t) => String(t.artist || '').toLowerCase(), album: (t) => String(t.album || '').toLowerCase(), time: (t) => t.duration_s || 0 };
  const ordered = () => (sortKey ? [...tracks].sort((a, b) => { const x = keyOf[sortKey](a), y = keyOf[sortKey](b); return (x < y ? -1 : x > y ? 1 : 0) * dir; }) : tracks);
  P.ensureRanks(tracks.slice(0, 300).map((t) => t.id));
  loadFlags();
  const rows = tracks.map((t, i) => {
    const tr = h('tr', { class: 'clickable', onclick: (e) => { if (e.target.closest('a,button,input')) return; if (sel.active) { toggle('track', t.id, t.title); return; } const list = ordered(); P.playQueue(list, list.indexOf(t), source); } },
      h('td', { class: 'num' }, t.number || i + 1),
      art ? h('td', null, artImg(t.thumb, 80, '')) : null,
      h('td', null, h('div', { class: 'ellipsis' }, flagSpan(t.id), t.title), h('div', { class: 'muted small ellipsis' },
        t.artist_id ? h('a', { href: `#/artist/${t.artist_id}`, onclick: (e) => e.stopPropagation() }, t.artist) : t.artist)),
      album ? h('td', { class: 'muted' + (t.album_id ? ' link' : ''), onclick: t.album_id ? (e) => { e.stopPropagation(); go(`#/album/${t.album_id}`); } : null },
        t.album_id ? h('a', { href: `#/album/${t.album_id}`, onclick: (e) => e.stopPropagation() }, t.album) : t.album) : null,
      h('td', null, rankBadge(t.id)),
      h('td', { class: 'time' }, fmtTime(t.duration_s)),
      h('td', { class: 'act' }, h('button', { class: 'icon ic', title: 'More', onclick: (e) => { e.stopPropagation(); const r = e.currentTarget.getBoundingClientRect(); trackMenu(t, r.left - 200, r.bottom, afterChange, false, creditArtist); } }, icon('more', 26))));
    tr.addEventListener('contextmenu', (e) => { e.preventDefault(); trackMenu(t, e.clientX, e.clientY, afterChange, false, creditArtist); });
    tr.dataset.id = t.id;
    const paintPick = () => tr.classList.toggle('picked', isPicked('track', t.id));
    paintPick();
    const off = onSelect(() => { if (tr.isConnected) paintPick(); else off(); });
    return tr;
  });
  const body = h('tbody', null, rows);
  const heads = [];
  const sortTh = (label, key) => {
    const th = h('th', { class: 'sortable', title: 'Click to sort up, again for down, again to clear', style: { cursor: 'pointer' } }, label);
    th.dataset.key = key; th.dataset.label = label;
    th.onclick = () => {
      if (sortKey !== key) { sortKey = key; dir = 1; } else if (dir === 1) dir = -1; else { sortKey = null; dir = 1; }
      const want = ordered();
      body.replaceChildren(...want.map((t) => rows[tracks.indexOf(t)]));
      for (const x of heads) x.textContent = x.dataset.label + (x.dataset.key === sortKey ? (dir === 1 ? ' ▲' : ' ▼') : '');
    };
    heads.push(th);
    return th;
  };
  const numTh = h('th', { style: { cursor: 'pointer' }, title: 'Back to the original order', onclick: () => { if (sortKey) { sortKey = null; dir = 1; body.replaceChildren(...rows); for (const x of heads) x.textContent = x.dataset.label; } } }, '#');
  const table = h('table', { class: 'tracks' },
    h('thead', null, h('tr', null, numTh, art ? h('th') : null, sortTh('Title', 'title'), album ? sortTh('Album', 'album') : null, h('th'), sortTh('Time', 'time'), h('th'))),
    body);
  const mark = () => { const id = P.current()?.id; for (const r of rows) r.classList.toggle('playing', r.dataset.id === id); };
  mark();
  P.on('track', () => { if (table.isConnected) mark(); });
  return table;
}

/** The "Select" button for a page: turns picking on or off. */
import { setActive } from './selection.js';
export function selectButton() {
  const b = h('button', { class: 'btn' }, 'Select');
  const paint = () => { b.textContent = sel.active ? 'Selecting…' : 'Select'; b.classList.toggle('sel', sel.active); };
  paint();
  b.onclick = () => setActive(!sel.active);
  const off = onSelect(() => { if (b.isConnected) paint(); else off(); });
  return b;
}

/** Sort buttons for a grid of albums: each press goes up, then down, then back to the default order. */
export function sortBar(options, onChange) {
  let key = null, dir = 1;
  const bar = h('div', { class: 'row small' }, h('span', { class: 'muted' }, 'Sort:'));
  const paint = () => { for (const b of bar.querySelectorAll('button[data-k]')) { const on = b.dataset.k === key; b.classList.toggle('sel', on); b.textContent = b.dataset.l + (on ? (dir === 1 ? ' ▲' : ' ▼') : ''); } };
  for (const [k, l] of options) {
    const b = h('button', { class: 'btn small', onclick: () => { if (key !== k) { key = k; dir = 1; } else if (dir === 1) dir = -1; else { key = null; dir = 1; } paint(); onChange(key, dir); } }, l);
    b.dataset.k = k; b.dataset.l = l; bar.append(b);
  }
  bar.append(h('button', { class: 'btn small', title: 'Back to the default order', onclick: () => { key = null; dir = 1; paint(); onChange(null, 1); } }, 'Clear'));
  return bar;
}
