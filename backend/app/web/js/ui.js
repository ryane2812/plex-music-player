// Small DOM helpers shared by every screen. Text is always inserted as text nodes, never as HTML.
import { icon, glyph } from './icons.js';
export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  // append/replaceChildren on these elements skip null/false (so `cond ? x : null` works) and flatten arrays
  const nativeAppend = el.append.bind(el), nativeReplace = el.replaceChildren.bind(el);
  const clean = (kids) => kids.flat(Infinity).filter((k) => k != null && k !== false).map((k) => (k.nodeType ? k : document.createTextNode(String(k))));
  el.append = (...k) => nativeAppend(...clean(k));
  el.replaceChildren = (...k) => nativeReplace(...clean(k));
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === 'value') el.value = v;
    else if (v === true) el.setAttribute(k, '');
    else el.setAttribute(k, v);
  }
  for (const kid of kids.flat(Infinity)) {
    if (kid == null || kid === false) continue;
    nativeAppend(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

export const fmtTime = (sec) => {
  sec = Math.max(0, Math.round(sec || 0));
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`;
};
export const fmtPrecise = (sec) => {
  sec = Math.max(0, sec || 0);
  const m = Math.floor(sec / 60);
  return `${m}:${(sec - m * 60).toFixed(2).padStart(5, '0')}`;
};
export const fmtMB = (b) => (b ? (b / 1048576).toFixed(1) + ' MB' : '');
export const when = (iso) => (iso || '').slice(0, 16).replace('T', ' ');

export function toast(msg, kind = 'info') {
  let box = document.querySelector('.toasts');
  if (!box) { box = h('div', { class: 'toasts' }); document.body.append(box); }
  const t = h('div', { class: 'toast ' + kind }, msg);
  box.append(t);
  setTimeout(() => t.remove(), kind === 'error' ? 8000 : 4000);
}

export function confirmDialog(title, text, okLabel = 'OK') {
  return new Promise((resolve) => {
    const done = (v) => { bg.remove(); resolve(v); };
    const bg = h('div', { class: 'dialog-bg', onclick: (e) => { if (e.target === bg) done(false); } },
      h('div', { class: 'dialog' },
        h('h3', null, title), h('p', { class: 'muted' }, text),
        h('div', { class: 'row', style: { justifyContent: 'flex-end' } },
          h('button', { class: 'btn', onclick: () => done(false) }, 'Cancel'),
          h('button', { class: 'btn primary', onclick: () => done(true) }, okLabel))));
    document.body.append(bg);
  });
}

/** Ask for one line of text, with optional suggestions. Resolves to the text, or null if cancelled. */
export function inputDialog(title, text, suggestions = [], okLabel = 'OK') {
  return new Promise((resolve) => {
    const done = (v) => { bg.remove(); resolve(v); };
    const input = h('input', { type: 'text', list: 'dlg-list', style: { width: '100%' } });
    const dl = h('datalist', { id: 'dlg-list' }, ...suggestions.slice(0, 3000).map((n) => h('option', { value: n })));
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') done(input.value.trim() || null); });
    const bg = h('div', { class: 'dialog-bg', onclick: (e) => { if (e.target === bg) done(null); } },
      h('div', { class: 'dialog' }, h('h3', null, title), h('p', { class: 'muted' }, text), dl, input,
        h('div', { class: 'row', style: { justifyContent: 'flex-end', marginTop: '12px' } },
          h('button', { class: 'btn', onclick: () => done(null) }, 'Cancel'),
          h('button', { class: 'btn primary', onclick: () => done(input.value.trim() || null) }, okLabel))));
    document.body.append(bg);
    input.focus();
  });
}

const pinMark = (on) => glyph(on ? 'star' : 'staroff', 20, on ? 'url(#pg)' : 'var(--muted)');

let openMenuEl = null;
export function closeMenu() { if (openMenuEl) { openMenuEl.remove(); openMenuEl = null; } }
// a click that is still opening a menu must not close it again (buttons that forget to stop the click reaching the page)
let justOpened = false;
document.addEventListener('click', () => { if (!justOpened) closeMenu(); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeMenu(); });

/** items: [{ic, label, run, danger}] or '-' for a divider. `ic` is an icon name from icons.js. */
export function openMenu(x, y, items, above = false) {
  closeMenu();
  justOpened = true; setTimeout(() => { justOpened = false; }, 0);
  const m = h('div', { class: 'menu', onclick: (e) => e.stopPropagation() },
    items.map((it) => {
      if (it === '-') return h('hr');
      const main = h('button', { class: it.danger ? 'danger' : '', style: it.onPin ? { flex: '1' } : null, onclick: () => { closeMenu(); it.run(); } },
        it.ic ? icon(it.ic, 26, false, it.danger) : null, h('span', null, it.label));
      if (!it.onPin) return main;
      // a star at the right pins this action as a button under the play button in the full player
      const star = h('button', { class: 'pinstar', style: { width: 'auto', flex: 'none' }, title: 'Pin as a button under the play button in the full player' }, pinMark(it.pinned));
      star.onclick = (e) => { e.stopPropagation(); it.pinned = !it.pinned; star.replaceChildren(pinMark(it.pinned)); it.onPin(it.pinned); };
      return h('div', { style: { display: 'flex', alignItems: 'center' } }, main, star);
    }));
  document.body.append(m);
  const r = m.getBoundingClientRect();
  m.style.left = Math.max(8, Math.min(x, innerWidth - r.width - 8)) + 'px';
  const top = above ? y - r.height : y;
  m.style.top = Math.max(8, Math.min(top, innerHeight - r.height - 8)) + 'px';
  openMenuEl = m;
}

export const loading = (t = 'Loading…') => h('p', { class: 'muted' }, t);

/** Runs an async action on a button: disables it, shows the result as a toast, reports errors. */
export function guard(btn, fn) {
  return async (...a) => {
    btn.disabled = true;
    try { await fn(...a); } catch (e) { toast(e.message || String(e), 'error'); } finally { btn.disabled = false; }
  };
}

export function debounce(fn, ms) {
  let t;
  return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); };
}

// The "I have backed up my music folder" tick, remembered in this browser so it only needs ticking once.
export function backupBox() {
  const box = h('input', { type: 'checkbox' });
  try { box.checked = localStorage.getItem('pmp_backup_ok') === '1'; } catch (e) {}
  box.addEventListener('change', () => { try { localStorage.setItem('pmp_backup_ok', box.checked ? '1' : '0'); } catch (e) {} });
  return box;
}
