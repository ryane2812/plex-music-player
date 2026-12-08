import { glyph } from '../icons.js';
import { api } from '../api.js';
import { h, toast, guard } from '../ui.js';
import * as P from '../player.js';

export default async function () {
  const root = h('div', null, h('h2', null, 'Messy artists'),
    h('p', { class: 'muted' }, 'Reading every artist can take a minute on a big library…'));
  const r = await api.suspicious();
  const keep = await api.keepList().catch(() => []);
  root.replaceChildren(h('h2', null, 'Messy artists'),
    h('p', { class: 'muted' }, `${r.suspicious} look odd, ${r.strong} of them strongly. Artists you keep are never flagged again.`));
  const list = h('div', { class: 'stack' });
  for (const a of r.artists) {
    const keepBtn = h('button', { class: 'btn small' }, 'This artist is real');
    const card = h('div', { class: 'card stack' },
      h('div', { class: 'row' }, h('b', { class: 'grow' }, a.name), h('span', { class: 'muted small' }, a.reasons.join(' · ')),
        h('a', { class: 'btn small primary', href: `#/cleanup/fix/${a.artist_id}` }, 'Fix tags'), keepBtn),
      h('div', { class: 'muted small mono' }, a.tracks.slice(0, 3).map((t) => h('div', null, t.file))));
    keepBtn.onclick = guard(keepBtn, async () => { await api.keepArtist(a.name); card.remove(); toast(`Kept "${a.name}"`); });
    list.append(card);
  }
  root.append(list);
  if (keep.length) {
    root.append(h('h3', null, 'Kept artists'), h('div', { class: 'chips' }, keep.map((k) => {
      const name = k.name || k;
      const b = h('button', { class: 'btn small', title: 'Stop keeping', style: { gap: '6px' } }, name, glyph('close', 14));
      b.onclick = guard(b, async () => { await api.unkeepArtist(name); b.remove(); });
      return b;
    })));
  }
  return root;
}
