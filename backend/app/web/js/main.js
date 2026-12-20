import { api, getKey, setKey, clearKey, ApiError } from './api.js';
import { h, loading, toast } from './ui.js';
import { buildShell, highlightNav } from './shell.js';
import * as P from './player.js';
import { applyAccent, applyBackground } from './theme.js';
import { icon, iconLabel } from './icons.js';
applyBackground();
applyAccent();

const routes = [];
const route = (pattern, loader) => routes.push([new RegExp('^' + pattern.replace(/:[a-z]+/gi, '([^/]+)') + '$'), loader]);

route('#/home', () => import('./views/home.js'));
route('#/library/:tab', () => import('./views/library.js'));
route('#/search/:q', () => import('./views/search.js'));
route('#/album/:id', () => import('./views/album.js'));
route('#/artist/:id', () => import('./views/artist.js'));
route('#/playlist/:id', () => import('./views/playlist.js'));
route('#/mix', () => import('./views/mix.js'));
route('#/ytm/:kind/:id', () => import('./views/ytm_detail.js'));
route('#/downloads', () => import('./views/downloads.js'));
route('#/discover', () => import('./views/discover.js'));
route('#/aiplaylist', () => import('./views/aiplaylist.js'));
route('#/moods', () => import('./views/moods.js'));
route('#/moods/:mood', () => import('./views/moods.js'));
route('#/settings', () => import('./views/settings.js'));
route('#/cleanup', () => import('./views/cleanup.js'));
route('#/cleanup/artists', () => import('./views/cleanup_artists.js'));
route('#/cleanup/artists/:tab', () => import('./views/cleanup_artists.js'));
route('#/merge', () => import('./views/merge.js'));
route('#/merge/:ids', () => import('./views/merge.js'));
route('#/cleanup/fix/:id', () => import('./views/cleanup_fix.js'));
route('#/bulk', () => import('./views/bulk.js'));
route('#/tags/:id', () => import('./views/tags.js'));
route('#/checks', () => import('./views/checks.js'));
route('#/checks/:kind', () => import('./views/check_list.js'));
route('#/pull/:name', () => import('./views/ytm_pull.js'));
route('#/pull/:name/:id', () => import('./views/ytm_pull.js'));
route('#/explicit', () => import('./views/explicit_fix.js'));
route('#/explicit/:album', () => import('./views/explicit_fix.js'));
route('#/flags', () => import('./views/flags.js'));
route('#/rename', () => import('./views/rename.js'));
route('#/rename/:scope/:id', () => import('./views/rename.js'));
route('#/trash', () => import('./views/trash.js'));
route('#/leftovers', () => import('./views/leftovers.js'));
route('#/changes', () => import('./views/changes.js'));
route('#/trim/:id', () => import('./views/trim.js'));

let main = null;
let renderToken = 0;

async function render() {
  const hash = decodeURI(location.hash || '#/home');
  highlightNav();
  const token = ++renderToken;
  for (const [re, loader] of routes) {
    const m = hash.match(re);
    if (!m) continue;
    main.replaceChildren(loading());
    main.scrollTop = 0;
    try {
      const mod = await loader();
      const el = await mod.default({ params: m.slice(1).map(decodeURIComponent), main });
      if (token !== renderToken) return;
      // pages opened from another page get a Back link (the edit and trim pages have their own)
      const needsBack = /^#\/(ytm|pull|explicit|album|artist|playlist|mix|aiplaylist|moods\/|bulk|merge|cleanup\/|checks|flags|rename|trash|leftovers|changes)/.test(hash);
      main.replaceChildren(needsBack ? h('a', { href: '#/home', class: 'backlink', onclick: (e) => { e.preventDefault(); if (history.length > 1) history.back(); else location.hash = '#/home'; } }, '‹ Back') : null, el);
    } catch (e) {
      if (token !== renderToken) return;
      if (e instanceof ApiError && e.status === 401) { showLogin(); return; }
      main.replaceChildren(h('p', { class: 'err' }, 'Something went wrong: ' + (e.message || e)),
        h('button', { class: 'btn', onclick: render }, 'Try again'));
    }
    return;
  }
  main.replaceChildren(h('p', { class: 'muted' }, 'Page not found. '), h('a', { href: '#/home' }, 'Go home'));
}

function showLogin(message) {
  const app = document.getElementById('app');
  const key = h('input', { type: 'password', placeholder: 'API key', autofocus: true });
  const msg = h('p', { class: 'err' }, message || '');
  const submit = async () => {
    setKey(key.value.trim());
    try { await api.status(); start(); } catch (e) {
      if (e instanceof ApiError && e.status === 401) { msg.textContent = 'That key was not accepted.'; return; }
      start(); // the key is fine; Plex or the network may be down, which the screens will report
    }
  };
  key.addEventListener('keydown', (e) => { if (e.key === 'Enter') submit(); });
  app.replaceChildren(h('div', { class: 'login stack' },
    h('h2', { class: 'row' }, icon('music', 34), 'Prex'),
    h('p', { class: 'muted' }, 'Enter the API key from your server settings (the API_KEY value in the Dockge .env box).'),
    key, msg, h('button', { class: 'btn primary', onclick: submit }, 'Connect')));
}

function start() {
  const app = document.getElementById('app');
  const { shell, main: m } = buildShell();
  main = m;
  app.replaceChildren(shell);
  if (!location.hash) location.hash = '#/home';
  render();
}

addEventListener('hashchange', () => { if (main) render(); });
if (getKey()) start(); else showLogin();

if ('serviceWorker' in navigator) { /* the page works online only, so there is nothing to cache */ }
