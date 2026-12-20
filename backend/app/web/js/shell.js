// The frame around every screen: sidebar, player bar and queue.
import { api, artUrl, clearKey, streamUrl } from './api.js';
import { h, fmtTime, openMenu, debounce, toast, guard, confirmDialog } from './ui.js';
import * as P from './player.js';
import { sel, onSelect, clearAll, done } from './selection.js';
import { go, artImg, trackMenu, rankBadge, flagSpan, loadFlags } from './components.js';
import { icon, setIcon, prexLogo, paintFavicon } from './icons.js';
import { updateNow } from './updater.js';
import { openFullPlayer } from './fullplayer.js';
import { aiCard, playAiSearch } from './aicard.js';

export function buildShell() {
  const main = h('div', { class: 'main', id: 'main' });
  const queuePanel = h('div', { class: 'queue', id: 'queue' });
  const shell = h('div', { class: 'shell' }, buildSidebar(), main, buildSelectBar(), h('div', { class: 'playerbar' }, ...buildPlayerBar(shell0 => shell0)));
  // queue panel toggling
  let open = false;
  const toggleQueue = () => {
    open = !open;
    shell.classList.toggle('queue-open', open);
    if (open) { shell.insertBefore(queuePanel, shell.querySelector('.playerbar')); renderQueue(queuePanel); } else queuePanel.remove();
  };
  // clicking empty space in the player bar opens the full player
  shell.querySelector('.playerbar').addEventListener('click', (e) => {
    if (e.target.closest('button,a,input,canvas')) return;
    openFullPlayer(renderQueue);
  });
  shell.toggleQueue = toggleQueue;
  window.__toggleQueue = toggleQueue;
  P.on('queue', () => { if (open) renderQueue(queuePanel); });
  P.on('track', () => { if (open) renderQueue(queuePanel); });
  P.on('ai', () => { if (open) renderQueue(queuePanel); });
  watchForUpdates(shell);
  return { shell, main };
}

// A slim bar when GitHub has a newer server than the one running, or when the server was just updated.
function watchForUpdates(shell) {
  let first = null, dismissed = '';
  const bar = h('div', { class: 'updatebar', hidden: true });
  document.body.append(bar);
  const show = (text, ...btns) => {
    bar.replaceChildren(icon('settings', 24), h('span', { class: 'grow' }, text), ...btns,
      h('button', { class: 'btn small', onclick: () => { dismissed = text; bar.hidden = true; } }, 'Hide'));
    bar.hidden = false;
  };
  const check = async () => {
    try {
      const r = await api.updateCheck();
      if (first === null) first = r.built_at;
      let text = '';
      if (r.built_at && first && r.built_at !== first) text = `Prex was updated${r.version && r.version.version ? ' to ' + r.version.version : ''}. Reload to use the new version.`;
      else if (r.available && r.latest) text = `Update available: ${r.latest.version ? 'Prex ' + r.latest.version : r.latest.sha}${r.version && r.version.version && r.version.version !== 'dev' ? ' (you have ' + r.version.version + ')' : ''}: ${r.latest.message}.` + (r.can_apply ? '' : ' In Dockge, press Redeploy on the Prex stack, then Reload.');
      if (!text) { bar.hidden = true; return; }
      if (text !== dismissed) {
        const now = h('button', { class: 'btn primary small' }, r.can_apply && r.available ? 'Update now' : 'Reload');
        now.onclick = () => { if (r.can_apply && r.available) updateNow((x) => show(x)); else location.reload(); };
        show(text, now);
      }
    } catch (e) { /* offline or not signed in: say nothing */ }
  };
  check();
  setInterval(check, 10 * 60 * 1000);
}

/** A heading that folds its links away. It remembers whether you left it open, and opens itself when you are inside it. */
function foldGroup(title, key, links) {
  let closed = false;
  try { closed = localStorage.getItem(key) === '1'; } catch (e) {}
  const body = h('div', null, ...links);
  const arrow = h('span', { class: 'chev' }, '▾');
  const head = h('button', { class: 'label foldhead', title: 'Show or hide' }, arrow, ' ' + title);
  const paint = () => { body.style.display = closed ? 'none' : ''; arrow.textContent = closed ? '▸' : '▾'; };
  head.onclick = () => { closed = !closed; try { localStorage.setItem(key, closed ? '1' : '0'); } catch (e) {} paint(); };
  // being on one of its pages opens it
  const inside = () => { if (closed && links.some((a) => a.dataset.href === (location.hash || '').split('?')[0])) { closed = false; paint(); } };
  addEventListener('hashchange', inside);
  paint();
  return h('div', null, head, body);
}

function buildSidebar() {
  paintFavicon();
  const search = h('input', { type: 'search', placeholder: 'Search', id: 'q' });
  search.addEventListener('input', debounce(() => { const q = search.value.trim(); if (q.length >= 2) go('#/search/' + encodeURIComponent(q)); }, 350));
  // Enter runs the top row: an AI search when the text reads like a request ("Logic and friends"), else the normal search
  search.addEventListener('keydown', async (e) => {
    const q = search.value.trim();
    if (e.key !== 'Enter' || !q) return;
    go('#/search/' + encodeURIComponent(q));
    try { if ((await api.aiHint(q)).ai) playAiSearch(q); } catch { /* normal search only */ }
  });
  const link = (href, text, cls = '', ic = null) => h('a', { href, class: cls, 'data-href': href }, ic ? icon(ic, 26) : null, text);
  return h('div', { class: 'sidebar' },
    h('h1', { class: 'row' }, prexLogo(28), 'Prex'), search,
    h('div', { class: 'nav' },
      link('#/home', 'Home', '', 'home'), link('#/library/artists', 'Library', '', 'music'), link('#/mix', 'Daily Mix', '', 'daily'), link('#/aiplaylist', 'AI playlist', '', 'wand'), link('#/moods', 'Moods', '', 'list'), link('#/discover', 'Discover', '', 'discover'), link('#/downloads', 'Download history', '', 'download'),
      foldGroup('Cleanup', 'pmp_fold_cleanup', [
        link('#/cleanup', 'Overview', 'sub'), link('#/cleanup/artists', 'Messy artists', 'sub'), link('#/checks', 'Checks', 'sub'),
        link('#/flags', 'Flagged songs', 'sub'), link('#/rename', 'Rename files', 'sub'), link('#/trash', 'Trash', 'sub'), link('#/leftovers', 'Leftover folders', 'sub'), link('#/changes', 'Changes and undo', 'sub')]),
      h('div', { class: 'label' }, ' '),
      link('#/settings', 'Settings', '', 'settings')),
    verLabel,
  );
}

// the running version, bottom of the sidebar: "Prex build 72 · ab12cd3"
const verLabel = h('div', { class: 'verlabel muted small' }, '');
api.updateCheck().then((u) => {
  const v = u.version;
  if (!v) return;
  verLabel.textContent = `Prex ${v.version || 'dev'}`;
  verLabel.title = [v.sha && 'commit ' + v.sha, v.build && 'build ' + v.build, u.built_at && 'built ' + new Date(u.built_at * 1000).toLocaleString()].filter(Boolean).join(' · ');
}).catch(() => {});

export function highlightNav() {
  const cur = location.hash || '#/home';
  for (const a of document.querySelectorAll('.nav a')) {
    const href = a.dataset.href;
    const base = href.split('/').slice(0, 2).join('/');
    a.classList.toggle('active', cur === href || (href.split('/').length === 2 && cur.startsWith(base) && !['#/cleanup'].includes(href)) || (href === '#/library/artists' && cur.startsWith('#/library')));
  }
}

function buildPlayerBar() {
  let art = h("div", { class: "ph" });
  const title = h('div', { class: 'pb-title ellipsis' }, 'Nothing playing');
  const sub = h('div', { class: 'muted small ellipsis' });
  const left = h('div', { class: 'pb-left' }, art, h('div', { style: { minWidth: 0 } }, title, sub));
  left.addEventListener('contextmenu', (e) => { const t = P.current(); if (t) { e.preventDefault(); trackMenu(t, e.clientX, e.clientY); } });

  const playBtn = h('button', { class: 'play ic', onclick: P.toggle, title: 'Play / pause (space)' }, icon('play', 48));
  const more = h('button', { class: 'icon ic', title: 'More', onclick: (e) => { e.stopPropagation(); const t = P.current(); if (t) { const r = e.currentTarget.getBoundingClientRect(); trackMenu(t, r.left - 200, r.top - 8, undefined, true); } } }, icon('more', 32));
  const controls = h('div', { class: 'controls' },
    h('button', { class: 'icon ic', onclick: P.previous, title: 'Previous (p)' }, icon('prev', 36)), playBtn, h('button', { class: 'icon ic', onclick: P.next, title: 'Next (n)' }, icon('next', 36)));

  const wave = h('canvas');
  const tcur = h('span', { class: 't' }, '0:00');
  const tend = h('span', { class: 't', style: { textAlign: 'right' } }, '0:00');
  const seek = h('div', { class: 'seek' }, tcur, wave, tend);
  const center = h('div', { class: 'pb-center' }, controls, seek);

  const like = h('button', { class: 'icon ic', title: 'Really like', onclick: () => { const t = P.current(); if (t) P.setLike(t.id, 'like').then(() => toast(P.state.ranks.get(t.id)?.manual === 'like' ? 'Marked: really like' : 'Like removed')); } }, icon('heart', 32));
  const never = h('button', { class: 'icon ic', title: 'Never again', onclick: () => { const t = P.current(); if (t) P.setLike(t.id, 'never').then(() => toast(P.state.ranks.get(t.id)?.manual === 'never' ? 'Marked: never again' : 'Never again removed')); } }, icon('block', 32));
  const qbtn = h('button', { class: 'icon ic', title: 'Queue', onclick: () => window.__toggleQueue?.() }, icon('list', 32));
  const vol = h('input', { type: 'range', min: 0, max: 1, step: 0.01, value: P.getVolume() });
  vol.addEventListener('input', () => P.setVolume(Number(vol.value)));
  const right = h('div', { class: 'pb-right' }, like, never, more, qbtn, vol);

  // waveform
  let points = [];
  let waveFor = null;
  const draw = () => {
    const dpr = devicePixelRatio || 1;
    const w = wave.clientWidth, hh = wave.clientHeight;
    if (!w) return;
    wave.width = w * dpr; wave.height = hh * dpr;
    const g = wave.getContext('2d');
    g.scale(dpr, dpr);
    const a = P.getAudio();
    const dur = a.duration && isFinite(a.duration) ? a.duration : (P.current()?.duration_s || 0);
    const frac = dur ? Math.min(1, a.currentTime / dur) : 0;
    const style = getComputedStyle(document.documentElement);
    const acc = g.createLinearGradient(0, 0, w, 0), rest = '#5b6577';
    acc.addColorStop(0, style.getPropertyValue('--accent').trim()); acc.addColorStop(1, style.getPropertyValue('--accent2').trim());
    if (points.length > 8) {
      const bw = w / points.length;
      points.forEach((p, i) => {
        const hgt = Math.max(2, p * hh);
        g.fillStyle = (i + 0.5) / points.length <= frac ? acc : '#5b6577';
        g.fillRect(i * bw, (hh - hgt) / 2, Math.max(1, bw - 1), hgt);
      });
    } else {
      g.fillStyle = rest; g.fillRect(0, hh / 2 - 2, w, 4);
      g.fillStyle = acc; g.fillRect(0, hh / 2 - 2, w * frac, 4);
    }
  };
  wave.addEventListener('click', (e) => {
    const a = P.getAudio();
    const dur = a.duration && isFinite(a.duration) ? a.duration : (P.current()?.duration_s || 0);
    const r = wave.getBoundingClientRect();
    if (dur) P.seek(((e.clientX - r.left) / r.width) * dur);
  });
  const refresh = async () => {
    const t = P.current();
    title.textContent = t ? t.title : 'Nothing playing';
    sub.replaceChildren(...(t ? [t.artist_id ? h('a', { href: `#/artist/${t.artist_id}` }, t.artist) : (t.artist || ''), ' · ', t.album_id ? h('a', { href: `#/album/${t.album_id}` }, t.album) : (t.album || '')] : []));
    const img = t && t.thumb ? artImg(t.thumb, 120, '', 60) : h('div', { class: 'ph' });
    art.replaceWith(img); art = img; // eslint-disable-line no-func-assign
    tend.textContent = fmtTime(t?.duration_s);
    if (t && waveFor !== t.id) {
      waveFor = t.id; points = [];
      try { const p = await api.waveform(t.id, 200); if (waveFor === t.id) points = p; } catch { /* no waveform */ }
    }
    draw();
  };
  // the heart and the cross light up when set, so you can see they registered
  const paintLike = () => {
    const t = P.current(), m = t ? P.state.ranks.get(t.id)?.manual : null;
    setIcon(like, 'heart', 32, m === 'like');
        like.title = m === 'like' ? 'Really liked (click to remove)' : 'Really like';
    setIcon(never, 'block', 32, m === 'never');
    never.classList.toggle('on-never', m === 'never');
    never.title = m === 'never' ? 'Never again is on (click to remove)' : 'Never again';
  };
  P.on('ranks', paintLike); P.on('track', paintLike); paintLike();
  P.on('track', refresh);
  P.on('queue', refresh);
  P.on('state', () => { setIcon(playBtn, P.state.playing ? 'pause' : 'play', 48); });
  P.on('time', () => { const a = P.getAudio(); tcur.textContent = fmtTime(a.currentTime); draw(); });
  addEventListener('resize', draw);
  addEventListener('themechange', draw);
  setTimeout(refresh, 0);
  return [left, center, right];
}

let drag = -1;
function renderQueue(panel) {
  const q = P.state.queue;
  P.ensureRanks(q.slice(0, 300).map((t) => t.id));
  loadFlags();
  panel.replaceChildren(
    ...[aiCard({ compact: true })].filter(Boolean),
    h('div', { class: 'row', style: { marginBottom: '8px' } }, h('b', { class: 'grow' }, 'Queue'), h('span', { class: 'muted small' }, P.state.source)),
    ...q.map((t, i) => h('div', { class: 'qitem' + (i === P.state.index ? ' cur' : ''), draggable: 'true', title: 'Drag to reorder', onclick: () => P.jumpTo(i),
      ondragstart: (e) => { e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', String(i)); drag = i; e.currentTarget.classList.add('dragging'); },
      ondragend: () => { drag = -1; panel.querySelectorAll('.dragging,.dropabove,.dropbelow').forEach((x) => x.classList.remove('dragging', 'dropabove', 'dropbelow')); },
      ondragover: (e) => {
        if (drag < 0) return;
        e.preventDefault(); e.dataTransfer.dropEffect = 'move';
        const r = e.currentTarget.getBoundingClientRect(), below = e.clientY > r.top + r.height / 2;
        panel.querySelectorAll('.dropabove,.dropbelow').forEach((x) => x.classList.remove('dropabove', 'dropbelow'));
        e.currentTarget.classList.add(below ? 'dropbelow' : 'dropabove');
      },
      ondrop: (e) => {
        e.preventDefault();
        const r = e.currentTarget.getBoundingClientRect(), below = e.clientY > r.top + r.height / 2;
        let to = i + (below ? 1 : 0);
        if (drag < to) to--;
        const from = drag; drag = -1;
        P.moveItem(from, to);
      } },
      artImg(t.thumb, 80, '', 40),
      h('div', { class: 'grow' }, h('div', { class: 'ellipsis' }, flagSpan(t.id), t.title), h('div', { class: 'muted small ellipsis' }, t.artist || '')),
      rankBadge(t.id),
      h('button', { class: 'icon ic', title: 'More', onclick: (e) => { e.stopPropagation(); const r = e.currentTarget.getBoundingClientRect(); trackMenu(t, Math.max(8, r.left - 220), r.bottom, undefined, false); } }, icon('more', 24)),
      h('button', { class: 'icon ic', title: 'Remove', onclick: (e) => { e.stopPropagation(); P.removeAt(i); } }, icon('close', 24)))));
  const cur = panel.querySelector('.cur');
  if (cur) cur.scrollIntoView({ block: 'nearest' });
}

// If a song will not play, say why instead of failing silently.
P.on('error', async () => {
  const t = P.current();
  if (!t) return;
  let why = '';
  if (P.state.startProblem) { why = ` (${P.state.startProblem})`; P.state.startProblem = ''; toast(`Could not play "${t.title}"${why}`, 'error'); return; }
  try {
    const r = await fetch(streamUrl(t.id), { headers: { Range: 'bytes=0-0' } });
    if (!r.ok) why = ' (' + ((await r.json().catch(() => ({}))).detail || r.status) + ')';
  } catch (e) { why = ' (cannot reach the server)'; }
  toast(`Could not play "${t.title}"${why}`, 'error');
});

// The bar that appears while picking items to edit together.
function buildSelectBar() {
  const count = h('span', null, '');
  const edit = h('button', { class: 'btn primary', onclick: () => go('#/bulk') }, 'Edit selected');
  // merge needs two or more artists and nothing else
  const merge = h('button', { class: 'btn', title: 'Merge the selected artists into one', onclick: () => {
    const ids = [...sel.items.values()].map((p) => p.id);
    done();
    go('#/merge/' + ids.join(','));
  } }, 'Merge');
  const del = h('button', { class: 'btn delete', title: 'Move the selected songs to the cleanup trash' }, 'Delete');
  del.onclick = guard(del, async () => {
    const ids = new Set();
    for (const p of [...sel.items.values()]) {
      if (p.kind === 'track') ids.add(String(p.id));
      else if (p.kind === 'album') (await api.albumTracks(p.id)).forEach((t) => ids.add(String(t.id)));
      else if (p.kind === 'artist') for (const a of await api.artistAlbums(p.id)) (await api.albumTracks(a.id)).forEach((t) => ids.add(String(t.id)));
    }
    if (!ids.size) { toast('No songs found in the selection', 'error'); return; }
    if (!(await confirmDialog('Move to trash', `Move ${ids.size} song${ids.size === 1 ? '' : 's'} to the cleanup trash? You can restore them from Library cleanup, Trash.`, 'Delete'))) return;
    const r = await api.deleteFiles([...ids]);
    toast(`Moved ${r.moved} file(s) to the trash. Plex is rescanning.`);
    done();
  });
  const bar = h('div', { class: 'selectbar', style: { display: 'none' } }, count, edit, merge, del,
    h('button', { class: 'btn', onclick: () => clearAll() }, 'Clear'), h('button', { class: 'btn', onclick: () => done() }, 'Done'));
  const paint = () => {
    bar.style.display = (sel.active || sel.items.size) && !location.hash.startsWith('#/bulk') ? 'flex' : 'none';
    const n = sel.items.size;
    count.textContent = n ? `${n} selected` : 'Click items to select them';
    edit.disabled = !n; del.disabled = !n;
    const artists = [...sel.items.values()].filter((p) => p.kind === 'artist').length;
    merge.style.display = artists >= 2 && artists === n ? '' : 'none';
  };
  onSelect(paint);
  window.addEventListener('hashchange', paint);
  return bar;
}
