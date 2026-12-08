import { api } from '../api.js';
import { iconLabel } from '../icons.js';
import { h, toast } from '../ui.js';
import { sortBar, tile, albumMenu, artistTracks, shuffle, go, trackTable, groupBadge, selectButton } from '../components.js';
import * as P from '../player.js';

export default async function ({ params: [id] }) {
  const [own, cr, all, rules] = await Promise.all([api.artistAlbums(id), api.credits(id).catch(() => null), api.artists().catch(() => []),
    api.releaseRules().catch(() => ({ single_max: 3, ep_max: 6, ep_title: true }))]);
  const shared = cr?.shared_albums || []; // albums credited to several artists show under each of them
  const features = cr?.features || [];
  const name = all.find((a) => a.id === id)?.name || own[0]?.artist || 'Artist';
  const root = h('div');
  const play = (sh) => async () => {
    try { const t = await artistTracks(id); P.playQueue(sh ? shuffle(t) : t, 0, name); } catch (e) { toast(e.message, 'error'); }
  };
  const albumTile = (a, sub) => tile({ thumb: a.thumb, title: a.title, sub, href: `#/album/${a.id}`, onMenu: (x, y) => albumMenu(a, x, y, shared.includes(a) ? id : null, () => location.reload()) });
  root.append(h('h2', null, groupBadge('artist', id), name),
    h('div', { class: 'row', style: { marginBottom: '8px' } },
      h('button', { class: 'btn primary', onclick: play(false) }, iconLabel('play', 'Play all')),
      h('button', { class: 'btn', onclick: play(true) }, 'Shuffle'),
      h('button', { class: 'btn', title: 'Endless songs that sound like this artist', onclick: async () => { try { toast('Starting radio…'); await P.startRadio('artist', id); } catch (e) { toast(e.message, 'error'); } } }, iconLabel('radio', 'Radio')),
      h('button', { class: 'btn', onclick: () => go(`#/rename/artist/${id}`) }, 'Rename files…'),
      h('a', { class: 'btn', href: `#/pull/${encodeURIComponent(name)}`, title: 'Find everything this artist has on YouTube Music that you do not have' }, 'Get missing music…'), selectButton()),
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
    root.append(h('h3', null, `Features (${features.length})`),
      h('p', { class: 'muted small' }, 'Songs where this artist is a guest or collaborator. They are filed under another artist.'),
      trackTable(features, { source: `${name}: features`, art: true, creditArtist: id, afterChange: () => location.reload() }));
  } else if (cr && !cr.ready) {
    root.append(h('p', { class: 'muted small' }, 'Still working out features and shared albums. Reload in a minute.'));
  }
  return root;
}
