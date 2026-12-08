// The icon set (see "Design language" in CLAUDE.md): rounded line drawings in the colour gradient, on a dark tile
// with a gradient edge. Switched on, the tile fills with the gradient. Never use emoji or text symbols as icons.
const NS = 'http://www.w3.org/2000/svg';
const line = (d, w = 2.2) => `<path d="${d}" fill="none" stroke="C" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`;
const solid = (d) => `<path d="${d}" fill="C" stroke="C" stroke-width="1.2" stroke-linejoin="round"/>`;
const dot = (x, y, r = 1.4) => `<circle cx="${x}" cy="${y}" r="${r}" fill="C"/>`;
const STAR = 'M12 5.5l2 4.3 4.6.6-3.4 3.2.9 4.6-4.1-2.3-4.1 2.3.9-4.6-3.4-3.2 4.6-.6z';
const EYES = dot(8.7, 9.5) + dot(15.3, 9.5);
const BLOCK = line('M12 5.5a6.5 6.5 0 1 0 0 13a6.5 6.5 0 1 0 0-13zM7.4 16.6l9.2-9.2');
const PERSON = 'M10 6a3 3 0 1 0 0 6a3 3 0 1 0 0-6zM4.5 18.5c.7-3 2.7-4.3 5.5-4.3 1.3 0 2.4.3 3.3.9';
const P = {
  // song ranking
  loved: solid('M8.2 12C5.6 10.1 5.4 8.4 6.1 7.5c.6-.8 1.6-.7 2.1.1.5-.8 1.5-.9 2.1-.1.7.9.5 2.6-2.1 4.5z') + solid('M15.8 12c-2.6-1.9-2.8-3.6-2.1-4.5.6-.8 1.6-.7 2.1.1.5-.8 1.5-.9 2.1-.1.7.9.5 2.6-2.1 4.5z') + solid('M7.5 14h9c-.7 3-2.6 4.3-4.5 4.3S8.2 17 7.5 14z'),
  liked: EYES + line('M7.8 14.5c2.4 3 6 3 8.4 0'),
  neutral: EYES + line('M8 15.5h8'),
  skipped: EYES + line('M8 16.8c2.2-3 5.8-3 8 0'),
  avoid: BLOCK,
  // marks
  explicit: line('M15.5 7h-7v10h7M8.5 12H14', 2.4),
  needsexplicit: line('M12 7H6v10h6M6 12h4.5') + line('M17.5 7v6') + dot(17.5, 17),
  done: line('M6 12.5l4 4l8-9', 2.6),
  warning: line('M12 5.5L19.5 18h-15zM12 10.5v3') + dot(12, 15.8, 1.1),
  star: solid(STAR),
  staroff: line(STAR, 1.6),
  // player
  play: solid('M9 6.5v11l9-5.5z'),
  pause: line('M9 7v10M15 7v10', 3.2),
  stop: solid('M7.5 7.5h9v9h-9z'),
  next: solid('M6.5 7v10l7.5-5z') + line('M17.5 7v10'),
  prev: solid('M17.5 7v10L10 12z') + line('M6.5 7v10'),
  shuffle: line('M5 8h3l7 8h3M5 16h3l7-8h3M16.5 5.5L19 8l-2.5 2.5M16.5 13.5L19 16l-2.5 2.5', 1.9),
  radio: dot(12, 12, 2) + line('M8.5 15.5a5 5 0 0 1 0-7M15.5 8.5a5 5 0 0 1 0 7M6 18a8.5 8.5 0 0 1 0-12M18 6a8.5 8.5 0 0 1 0 12', 1.8),
  heart: solid('M12 18.5C6.5 14.6 5.2 11.4 6.5 9c1.2-2.1 4-2.2 5.5-.2 1.5-2 4.3-1.9 5.5.2 1.3 2.4 0 5.6-5.5 9.5z'),
  block: BLOCK,
  playnext: solid('M5.5 12v7l5.5-3.5z') + line('M5.5 6h13M5.5 9h8M14 15.5h5', 1.9),
  queueadd: line('M5 7h13M5 11.5h13M5 16h6M16.5 14v6M13.5 17h6', 1.9),
  // actions and places
  flag: line('M7 19V5.5h10l-2.5 3.8L17 13H7'),
  broken: line('M7 5h7l3.5 3.5V19h-11V5zM13 5.5l-2.5 5 3 2.5-2.5 5.5', 1.8),
  artist: line('M12 5.5a3.2 3.2 0 1 0 0 6.4a3.2 3.2 0 1 0 0-6.4zM6 18.5c.8-3.2 3-4.5 6-4.5s5.2 1.3 6 4.5'),
  album: line('M12 5a7 7 0 1 0 0 14a7 7 0 1 0 0-14z') + dot(12, 12, 2),
  addartist: line(PERSON + 'M17 13v6M14 16h6', 1.9),
  removeartist: line(PERSON + 'M14 16h6', 1.9),
  edit: line('M6 18l.8-3.8L15.5 5.5l3 3-8.7 8.7zM13.5 7.5l3 3', 1.9),
  trim: line('M7 5.5a2 2 0 1 0 0 4a2 2 0 1 0 0-4zM7 14.5a2 2 0 1 0 0 4a2 2 0 1 0 0-4zM8.7 9l9.3 8M8.7 15l9.3-8', 1.9),
  trash: line('M5.5 7.5h13M9.5 7.5v-2h5v2M7.5 7.5l.8 11h7.4l.8-11M10.5 11v4M13.5 11v4', 1.8),
  rename: line('M5 8h8M5 12h7M5 16h8M16.5 6v12M14.5 6h4M14.5 18h4', 1.8),
  playlist: line('M5 7h12M5 11h8M5 15h6M17 17v-7l2.5 1.5', 1.9) + dot(15, 17, 2.2),
  home: line('M5.5 11.5L12 5.5l6.5 6M7.5 10.5v8h9v-8'),
  search: line('M11 6a5 5 0 1 0 0 10a5 5 0 1 0 0-10zM15 15l4 4'),
  music: line('M9.5 17V7l8-1.5v10') + dot(7.5, 17, 2.2) + dot(15.5, 15.5, 2.2),
  list: line('M10 7.5h8M10 12h8M10 16.5h8', 2) + dot(6.4, 7.5, 1.2) + dot(6.4, 12, 1.2) + dot(6.4, 16.5, 1.2),
  wand: solid('M10.5 4l1.7 5 5 1.7-5 1.7-1.7 5-1.7-5-5-1.7 5-1.7z') + solid('M18 14.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z'),
  daily: line('M12 8.5a3.5 3.5 0 1 0 0 7a3.5 3.5 0 1 0 0-7zM12 4v1.5M12 18.5V20M4 12h1.5M18.5 12H20M6.3 6.3l1.1 1.1M16.6 16.6l1.1 1.1M6.3 17.7l1.1-1.1M16.6 7.4l1.1-1.1', 1.8),
  discover: line('M12 5a7 7 0 1 0 0 14a7 7 0 1 0 0-14zM15 9l-2 4-4 2 2-4z', 1.8),
  download: line('M12 5v10M8 11.5l4 4 4-4M6 19h12'),
  settings: line('M7 6v12M12 6v12M17 6v12', 1.8) + dot(7, 9.5, 2.1) + dot(12, 14.5, 2.1) + dot(17, 10.5, 2.1),
  close: line('M7.5 7.5l9 9M16.5 7.5l-9 9', 2.4),
  more: dot(12, 6.8, 1.6) + dot(12, 12, 1.6) + dot(12, 17.2, 1.6),
  download: line('M12 5.5v9M8 11l4 4 4-4M7 18.5h10'),
};

function defs() {
  if (document.getElementById('pg-defs')) return;
  const s = document.createElementNS(NS, 'svg');
  s.id = 'pg-defs'; s.setAttribute('width', '0'); s.setAttribute('height', '0'); s.style.position = 'absolute';
  const stops = '<stop offset="0" style="stop-color:var(--accent)"/><stop offset="1" style="stop-color:var(--accent2)"/>';
  // pg: across the drawing (straight lines have no box of their own); pg-fill: across a whole tile
  s.innerHTML = `<defs><linearGradient id="pg" gradientUnits="userSpaceOnUse" x1="7" y1="7" x2="17" y2="17">${stops}</linearGradient><linearGradient id="pg-fill" x1="0" y1="0" x2="1" y2="1">${stops}</linearGradient></defs>`;
  document.body.prepend(s);
}

const paint = (name, colour) => (P[name] || '').replaceAll('"C"', `"${colour}"`);
function svg(size, inner) {
  defs();
  const s = document.createElementNS(NS, 'svg');
  s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('width', size); s.setAttribute('height', size);
  s.setAttribute('aria-hidden', 'true');
  s.classList.add('pi');
  s.innerHTML = inner;
  return s;
}

/** An icon on its tile. `on` fills the tile to show a switched-on state, `danger` turns it red. */
export function icon(name, size = 36, on = false, danger = false) {
  const fill = on ? 'url(#pg-fill)' : danger ? '#e5484d' : 'var(--tile)';
  const edge = danger ? '#e5484d' : 'url(#pg-fill)';
  const ink = on ? 'var(--accent-ink)' : danger ? '#fff' : 'url(#pg)';
  const scale = size < 28 ? 0.86 : 0.76;
  return svg(size, `<circle cx="12" cy="12" r="11.4" style="fill:${fill}" stroke="${edge}" stroke-width="1"/><g transform="translate(12 12) scale(${scale}) translate(-12 -12)">${paint(name, ink)}</g>`);
}

/** The bare drawing without a tile: pin stars, and drawings on a filled button. */
export function glyph(name, size = 18, colour = 'url(#pg)') { return svg(size, paint(name, colour)); }

/** Swap the icon inside a button. */
export function setIcon(btn, name, size, on = false) { btn.replaceChildren(icon(name, size, on)); }

/** Small icon followed by text, for buttons like "Play". */
export function iconLabel(name, text, size = 22, danger = false) {
  const w = document.createElement('span');
  w.className = 'il';
  w.append(icon(name, size, false, danger), document.createTextNode(text));
  return w;
}

/** The Prex logo: a tile in the accent colour with the P-and-play-button on it. Follows the colour set in Settings. */
export function prexLogo(px = 28) {
  const s = document.createElement('span');
  s.style.display = 'inline-flex';
  s.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120" width="${px}" height="${px}"><rect width="120" height="120" rx="28" fill="var(--accent)"/><g transform="translate(1.5,-7)"><path d="M40 94 V40 M40 40 H62 a21 21 0 0 1 0 42 H40" fill="none" stroke="var(--accent-ink)" stroke-width="12" stroke-linecap="round" stroke-linejoin="round"/><polygon points="56,52 56,70 71,61" fill="var(--accent-ink)"/></g></svg>`;
  return s;
}

/** Keeps the browser tab icon in the same colour. */
export function paintFavicon() {
  const st = getComputedStyle(document.documentElement);
  const bg = (st.getPropertyValue('--accent') || '#3dd6c4').trim(), ink = (st.getPropertyValue('--accent-ink') || '#0b1214').trim();
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120"><rect width="120" height="120" rx="28" fill="${bg}"/><g transform="translate(1.5,-7)"><path d="M40 94 V40 M40 40 H62 a21 21 0 0 1 0 42 H40" fill="none" stroke="${ink}" stroke-width="12" stroke-linecap="round" stroke-linejoin="round"/><polygon points="56,52 56,70 71,61" fill="${ink}"/></g></svg>`;
  let link = document.querySelector('link[rel="icon"]');
  if (!link) { link = document.createElement('link'); link.rel = 'icon'; document.head.append(link); }
  link.type = 'image/svg+xml';
  link.href = 'data:image/svg+xml,' + encodeURIComponent(svg);
}
addEventListener('themechange', paintFavicon);
