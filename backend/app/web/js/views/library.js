import { api } from '../api.js';
import { h, debounce } from '../ui.js';
import { tile, trackTable, albumMenu, artistMenu, go } from '../components.js';

const TABS = [['artists', 'Artists'], ['albums', 'Albums'], ['playlists', 'Playlists'], ['songs', 'Songs']];

export default async function ({ params: [tab] }) {
  const root = h('div');
  const filter = h('input', { type: 'search', placeholder: 'Filter this list', style: { maxWidth: '280px' } });
  root.append(h('h2', null, 'Library'),
    h('div', { class: 'row wrap', style: { marginBottom: '16px' } },
      h('div', { class: 'tabs', style: { margin: 0 } }, TABS.map(([k, label]) => h('button', { class: 'btn' + (k === tab ? ' sel' : ''), onclick: () => go('#/library/' + k) }, label))),
      tab !== 'songs' && tab !== 'playlists' ? filter : null));
  const body = h('div'); root.append(body);

  const showGrid = (items, mk) => {
    const q = filter.value.trim().toLowerCase();
    const list = q ? items.filter((x) => (x.name || x.title || '').toLowerCase().includes(q) || (x.artist || '').toLowerCase().includes(q)) : items;
    const grid = h('div', { class: 'grid' });
    let n = 0;
    const more = h('button', { class: 'btn', style: { marginTop: '16px' }, onclick: () => add() }, 'Show more');
    const add = () => { for (const x of list.slice(n, n + 120)) grid.append(mk(x)); n += 120; more.style.display = n >= list.length ? 'none' : ''; };
    add();
    body.replaceChildren(h('p', { class: 'muted small' }, `${list.length} items`), grid, more);
  };

  if (tab === 'artists') {
    const items = await api.artists();
    const draw = () => showGrid(items, (a) => tile({ thumb: a.thumb, title: a.name, round: true, href: `#/artist/${a.id}`, onMenu: (x, y) => artistMenu(a, x, y) }));
    filter.addEventListener('input', debounce(draw, 200)); draw();
  } else if (tab === 'albums') {
    const items = await api.albums();
    const draw = () => showGrid(items, (a) => tile({ thumb: a.thumb, title: a.title, sub: a.artist, href: `#/album/${a.id}`, onMenu: (x, y) => albumMenu(a, x, y) }));
    filter.addEventListener('input', debounce(draw, 200)); draw();
  } else if (tab === 'playlists') {
    const items = await api.playlists();
    body.replaceChildren(h('div', { class: 'grid' }, items.map((p) => tile({ thumb: p.thumb, title: p.title, sub: `${p.count} songs`, href: `#/playlist/${p.id}` }))));
  } else {
    let offset = 0;
    const all = [];
    const holder = h('div');
    const more = h('button', { class: 'btn', style: { marginTop: '16px' } }, 'Load more');
    const load = async () => {
      more.disabled = true;
      const page = await api.tracksPage(offset, 200);
      offset += 200; all.push(...page);
      holder.replaceChildren(trackTable(all, { source: 'Songs', art: true }));
      more.disabled = false; more.style.display = page.length < 200 ? 'none' : '';
    };
    more.addEventListener('click', load);
    body.replaceChildren(holder, more);
    await load();
  }
  return root;
}
