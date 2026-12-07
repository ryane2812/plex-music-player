// The icon set: a white shape on a round gradient circle that follows the accent colour (see theme.js).
const NS = 'http://www.w3.org/2000/svg';
const P = {
  play: '<path d="M8.5 5.5v13l11-6.5z"/>',
  pause: '<rect x="7" y="5.5" width="3.6" height="13" rx=".6"/><rect x="13.4" y="5.5" width="3.6" height="13" rx=".6"/>',
  next: '<path d="M6 6v12l9-6z"/><rect x="16" y="6" width="2.6" height="12" rx=".5"/>',
  prev: '<path d="M18 6v12l-9-6z"/><rect x="5.4" y="6" width="2.6" height="12" rx=".5"/>',
  wand: '<path d="M10.5 4l1.7 5 5 1.7-5 1.7-1.7 5-1.7-5-5-1.7 5-1.7z"/><path d="M18 14.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"/>',
  heart: '<path d="M12 19.2C5.6 14.6 4.4 11 5.8 8.6c1.2-2 4-2.2 6.2-.1 2.2-2.1 5-1.9 6.2.1 1.4 2.4.2 6-6.2 10.6z"/>',
  block: '<g fill="none" stroke="#fff" stroke-width="2.1" stroke-linecap="round"><circle cx="12" cy="12" r="6.4"/><path d="M7.6 16.4l8.8-8.8"/></g>',
  shuffle: '<g fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 8h3.5l5 8h3"/><path d="M5 16h3.5l5-8h3"/></g><path d="M16.4 5.6L20 8l-3.6 2.4zM16.4 13.6L20 16l-3.6 2.4z"/>',
  search: '<g fill="none" stroke="#fff" stroke-width="2.1" stroke-linecap="round"><circle cx="11" cy="11" r="5"/><path d="M15 15l4.2 4.2"/></g>',
  list: '<g fill="#fff"><circle cx="6.4" cy="7.5" r="1.2"/><circle cx="6.4" cy="12" r="1.2"/><circle cx="6.4" cy="16.5" r="1.2"/></g><g stroke="#fff" stroke-width="2" stroke-linecap="round"><path d="M10 7.5h8M10 12h8M10 16.5h8"/></g>',
  music: '<circle cx="8.4" cy="17" r="2.4"/><circle cx="16.6" cy="15.6" r="2.4"/><path d="M9.6 6.2l9-1.4v2.4l-9 1.4zM9.6 6.2h-1.2V17h1.2zM18.6 4.8h-1.2v10.8h1.2z"/>',
  close: '<g stroke="#fff" stroke-width="2.2" stroke-linecap="round"><path d="M7.5 7.5l9 9M16.5 7.5l-9 9"/></g>',
  more: '<g fill="#fff"><circle cx="12" cy="6.8" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="12" cy="17.2" r="1.5"/></g>',
  settings: '<g stroke="#fff" stroke-width="2" stroke-linecap="round"><path d="M7 6v12M12 6v12M17 6v12"/></g><g fill="#fff"><circle cx="7" cy="9.5" r="2"/><circle cx="12" cy="14.5" r="2"/><circle cx="17" cy="10.5" r="2"/></g>',
};

function defs() {
  if (document.getElementById('pg-defs')) return;
  const s = document.createElementNS(NS, 'svg');
  s.id = 'pg-defs'; s.setAttribute('width', '0'); s.setAttribute('height', '0'); s.style.position = 'absolute';
  s.innerHTML = '<defs><linearGradient id="pg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" style="stop-color:var(--accent)"/><stop offset="1" style="stop-color:var(--accent2)"/></linearGradient>' +
    '<linearGradient id="pg-on" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffb36b"/><stop offset="1" stop-color="#ff4d7d"/></linearGradient></defs>';
  document.body.prepend(s);
}

/** A round gradient icon. `on` turns it warm to show a switched-on state (liked, never). */
export function icon(name, size = 36, on = false) {
  defs();
  const s = document.createElementNS(NS, 'svg');
  s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('width', size); s.setAttribute('height', size);
  s.classList.add('pi');
  s.innerHTML = `<circle cx="12" cy="12" r="12" fill="url(#${on ? 'pg-on' : 'pg'})"/><g fill="#fff" transform="translate(12 12) scale(.82) translate(-12 -12)">${P[name] || ''}</g>`;
  return s;
}

/** Swap the icon inside a button. */
export function setIcon(btn, name, size, on = false) { btn.replaceChildren(icon(name, size, on)); }

/** Small icon followed by text, for buttons like "Play". */
export function iconLabel(name, text, size = 20) {
  const w = document.createElement('span');
  w.className = 'il';
  w.append(icon(name, size), document.createTextNode(text));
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
