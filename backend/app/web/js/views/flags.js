import { api } from '../api.js';
import { h, toast, guard, confirmDialog } from '../ui.js';
import { artImg } from '../components.js';
import * as P from '../player.js';

const LABEL = { explicit: 'Needs explicit version', removal: 'Remove', broken: 'Broken file', attention: 'Needs attention' };

export default async function () {
  const items = await api.flagsDetail();
  const root = h('div', { class: 'stack' }, h('h2', null, 'Flagged songs'));
  let filter = 'all';
  const chips = h('div', { class: 'chips' });
  const list = h('div', { class: 'stack' });
  const draw = () => {
    const shown = items.filter((i) => filter === 'all' || i.detail === filter);
    list.replaceChildren(...(shown.length ? shown.map((i) => {
      const card = h('div', { class: 'card row' }, artImg(i.thumb, 80, 'art', 48),
        h('div', { class: 'grow' }, h('b', { class: 'ellipsis' }, i.title), h('div', { class: 'muted small ellipsis' }, i.artist_id ? h('a', { href: `#/artist/${i.artist_id}` }, i.artist) : i.artist, (i.artist && i.album) ? ' · ' : '', i.album_id ? h('a', { href: `#/album/${i.album_id}` }, i.album) : i.album), h('div', { class: 'small ok' }, LABEL[i.detail] || i.detail)),
        h('button', { class: 'btn small', onclick: () => P.playQueue([i], 0, 'Flagged', { noLog: true }) }, 'Listen'),
        i.album_id ? h('a', { class: 'btn small', href: `#/album/${i.album_id}` }, 'Go to album') : null,
        h('a', { class: 'btn small', href: `#/tags/${i.id}` }, 'Edit tags'),
        (() => { const b = h('button', { class: 'btn small' }, 'Clear flag'); b.onclick = guard(b, async () => { await api.clearFlag(i.id); card.remove(); }); return b; })(),
        (() => { const b = h('button', { class: 'btn small danger' }, 'Delete'); b.onclick = guard(b, async () => {
          if (!(await confirmDialog('Move to trash', `Move "${i.title}" to the cleanup trash? You can restore it from the trash.`, 'Move to trash'))) return;
          const r = await api.deleteFiles([i.id]); await api.clearFlag(i.id).catch(() => {}); toast(`Moved ${r.moved} file(s). Plex is rescanning.`); card.remove(); }); return b; })());
      return card;
    }) : [h('p', { class: 'muted' }, 'No flagged songs.')]));
  };
  for (const [k, l] of [['all', 'All'], ['explicit', 'Explicit'], ['removal', 'Remove'], ['broken', 'Broken'], ['attention', 'Attention']])
    chips.append(h('button', { class: 'btn' + (k === 'all' ? ' sel' : ''), onclick: (e) => { filter = k; [...chips.children].forEach((c) => c.classList.remove('sel')); e.currentTarget.classList.add('sel'); draw(); } }, l));
  root.append(h('button', { class: 'btn', title: 'Reads the explicit mark inside your music files so explicit songs show the explicit icon', onclick: async () => { await api.explicitScan(true); toast('Reading your files for explicit marks. This takes a while; the explicit icon appears as it goes.'); } }, 'Re-read explicit marks'), h('a', { class: 'btn primary', href: '#/explicit', title: 'Trash the marked copy if you already have another, otherwise download the explicit version' }, 'Fix "needs explicit" songs…'), chips, list); draw();
  return root;
}
