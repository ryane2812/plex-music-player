import { api } from '../api.js';
import { iconLabel } from '../icons.js';
import { h, toast } from '../ui.js';
import { sortBar, tile, albumMenu, artistTracks, go, trackTable, groupBadge, selectButton } from '../components.js';
import * as P from '../player.js';
import { compareView } from './compare.js';
import { dupesView } from './dupes.js';

export default async function ({ params: [id] }) {
  const [own, cr, rules] = await Promise.all([api.artistAlbums(id), api.credits(id).catch(() => null),
    api.releaseRules().catch(() => ({ single_max: 3, ep_max: 6, ep_title: true }))]);
  const shared = cr?.shared_albums || []; // albums credited to several artists show under each of them
  const features = cr?.features || [];
  // the name comes from their own albums; the whole artist list is only read for someone with none (guest-only artists)
  const name = own[0]?.artist || (await api.artists().catch(() => [])).find((a) => a.id === id)?.name || 'Artist';
  const root = h('div');
  const play = async () => {
    try { P.playQueue(await artistTracks(id), 0, name); } catch (e) { toast(e.message, 'error'); }
  };
  // Shuffle: every song of theirs, including ones they are a guest on, purely random (the server mixes them)
  const shuffleAll = async () => {
    try { P.playQueue((await api.artistShuffle(id)).tracks, 0, name); } catch (e) { toast(e.message, 'error'); }
  };
  const dupesBtn = h('button', { class: 'btn', 'aria-pressed': 'false', title: 'Songs you have more than once, and albums that do not match their YouTube Music tracklist' }, iconLabel('list', 'Duplicates'));
  const compareBtn = h('button', { class: 'btn', 'aria-pressed': 'false', title: 'Every release this artist has on YouTube Music next to the ones you have' }, iconLabel('discover', 'Compare to YouTube Music'));
  // Watch for new releases: Prex checks this artist on YouTube Music every night (on unless turned off)
  const watchBtn = h('button', { class: 'btn', 'aria-pressed': 'false', title: 'Prex checks this artist on YouTube Music every night and shows new releases on Home' }, iconLabel('discover', 'Watch for new releases'));
  const drawWatch = (on) => { watchBtn.setAttribute('aria-pressed', on ? 'true' : 'false'); watchBtn.classList.toggle('sel', on); watchBtn.replaceChildren(iconLabel('discover', on ? 'Watching for new releases' : 'Not watching for new releases')); };
  api.ytmWatch(name).then((r) => drawWatch(r.watched)).catch(() => watchBtn.remove());
  watchBtn.onclick = async () => {
    const on = watchBtn.getAttribute('aria-pressed') !== 'true';
    try { await api.ytmSetWatch(name, on); drawWatch(on); toast(on ? `Watching ${name} for new releases` : `Stopped watching ${name}`); } catch (e) { toast(e.message, 'error'); }
  };
  const albumTile = (a, sub) => tile({ thumb: a.thumb, title: a.title, sub, href: `#/album/${a.id}`, onMenu: (x, y) => albumMenu(a, x, y, shared.includes(a) ? id : null, () => location.reload()) });
  root.append(h('h2', null, groupBadge('artist', id), name),
    h('div', { class: 'row wrap', style: { marginBottom: '8px' } },
      h('button', { class: 'btn primary', onclick: play }, iconLabel('play', 'Play all')),
      h('button', { class: 'btn', title: 'Random order, all their songs including features', onclick: shuffleAll }, iconLabel('shuffle', 'Shuffle')),
      h('button', { class: 'btn', title: 'Endless radio: about 75% this artist (their songs, features and collaborators), 25% similar artists', onclick: async () => { try { toast('Starting radio…'); await P.startRadio('artist', id); } catch (e) { toast(e.message, 'error'); } } }, iconLabel('radio', 'Radio')),
      h('button', { class: 'btn', onclick: () => go(`#/rename/artist/${id}`) }, 'Rename files…'),
      h('a', { class: 'btn', href: `#/pull/${encodeURIComponent(name)}`, title: 'Find everything this artist has on YouTube Music that you do not have' }, 'Get missing music…'),
      compareBtn, dupesBtn, watchBtn, selectButton()));
  const library = h('div');
  library.append(
    ...(() => {
      // one list in release order: the artist's own albums and the shared ones together, split into albums, EPs and singles
      const all = [...own.map((x) => [x, x.year ? String(x.year) : '']), ...shared.map((x) => [x, x.artist || 'Shared album'])]
        .sort((x, y) => (x[0].year || 9999) - (y[0].year || 9999) || String(x[0].title).localeCompare(String(y[0].title)));
      // same rule as the phone app; the numbers come from Settings > Artist page
      const kind = (x) => {
        if (rules.ep_title && /\bEP\b/.test(x.title)) return 'EPs';
        if (x.tracks == null || x.tracks > rules.ep_max) return 'Albums';
        return x.tracks > rules.single_max ? 'EPs' : 'Singles';
      };
      const grid = (list) => {
        const g = h('div', { class: 'grid' });
        g.draw = (key, dir) => {
          const l = key ? [...list].sort((p, q) => { const x = key === 'year' ? (p[0].year || 0) : String(p[0].title).toLowerCase(), y = key === 'year' ? (q[0].year || 0) : String(q[0].title).toLowerCase(); return (x < y ? -1 : x > y ? 1 : 0) * dir; }) : list;
          g.replaceChildren(...l.map(([x, sub]) => albumTile(x, sub)));
        };
        g.draw(null, 1);
        return g;
      };
      const groups = ['Albums', 'EPs', 'Singles'].map((name) => [name, all.filter(([x]) => kind(x) === name)])
        .filter(([, list]) => list.length).map(([name, list]) => [name, list.length, grid(list)]);
      const bar = sortBar([['year', 'Year'], ['title', 'Title']], (k, d) => groups.forEach(([, , g]) => g.draw(k, d)));
      return [bar, ...groups.flatMap(([name, n, g]) => [h('h3', null, `${name} (${n})`), g])];
    })());
  if (features.length) {
    library.append(h('h3', null, `Features (${features.length})`),
      h('p', { class: 'muted small' }, 'Songs where this artist is a guest or collaborator. They are filed under another artist.'),
      trackTable(features, { source: `${name}: features`, art: true, creditArtist: id, afterChange: () => location.reload() }));
  } else if (cr && !cr.ready) {
    library.append(h('p', { class: 'muted small' }, 'Still working out features and shared albums. Reload in a minute.'));
  }
  // Compare to YouTube Music and Duplicates swap the album grids for their own view; remembered per artist for this visit
  const modeKey = `prex-compare-${id}`;
  const show = (mode) => {
    try { sessionStorage.setItem(modeKey, mode); } catch { /* private mode */ }
    for (const [btn, m] of [[compareBtn, 'compare'], [dupesBtn, 'dupes']]) { btn.classList.toggle('sel', mode === m); btn.setAttribute('aria-pressed', String(mode === m)); }
    const back = () => show('');
    root.replaceChildren(...head, mode === 'compare' ? compareView({ id, name, rules, onExit: back }) : mode === 'dupes' ? dupesView({ id, name, onExit: back }) : library);
  };
  compareBtn.onclick = () => show(compareBtn.classList.contains('sel') ? '' : 'compare');
  dupesBtn.onclick = () => show(dupesBtn.classList.contains('sel') ? '' : 'dupes');
  const head = [...root.childNodes];
  let start = '';
  try { start = sessionStorage.getItem(modeKey) || ''; } catch { /* private mode */ }
  show(start === '1' ? 'compare' : start);
  return root;
}
