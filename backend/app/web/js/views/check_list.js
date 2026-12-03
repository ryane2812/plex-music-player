import { api } from '../api.js';
import { h, toast, guard, confirmDialog, fmtTime, fmtMB } from '../ui.js';
import { artImg, go } from '../components.js';
import * as P from '../player.js';

const asTrack = (i) => ({ id: i.id, title: i.title, artist: i.artist, artist_id: i.artist_id, album: i.album, album_id: i.album_id, number: i.number, duration_s: i.duration_s, thumb: i.thumb });

export default async function ({ params: [kind] }) {
  const titles = { duplicates: 'Duplicates', unplayable: "Won't play", 'missing-tags': 'Missing tags' };
  const root = h('div', { class: 'stack' }, h('a', { href: '#/checks', class: 'muted' }, '‹ Checks'), h('h2', null, titles[kind] || kind));
  const list = h('div', { class: 'stack' });
  root.append(list);
  const reload = () => go('#/checks/' + kind + '?' + Date.now()) ;
  const data = await api.checkList(kind);
  const trash = async (ids) => {
    if (!(await confirmDialog('Move to trash', `Move ${ids.length} file(s) to the cleanup trash? You can restore them from the trash.`, 'Move to trash'))) return false;
    const r = await api.deleteFiles(ids); toast(`Moved ${r.moved} file(s). Plex is rescanning.`); return true;
  };
  if (!data.length) list.append(h('p', { class: 'muted' }, 'Nothing found.'));

  if (kind === 'duplicates') {
    for (const g of data) {
      const maxDur = Math.max(...g.items.map((i) => i.duration_s));
      let keepId = (g.items.find((i) => i.keep) || g.items[0]).id;
      const card = h('div', { class: 'card stack' }, h('b', null, `${g.items[0].artist || ''} — ${g.items[0].title}`));
      const boxes = [];
      const paint = () => boxes.forEach(({ id, box, btn }) => { box.style.background = id === keepId ? 'rgba(61,214,196,.12)' : 'var(--bg)'; btn.textContent = id === keepId ? 'Keeping' : 'Keep this'; btn.classList.toggle('sel', id === keepId); });
      for (const it of g.items) {
        const canvas = h('canvas', { class: 'dupwave', style: { width: (it.duration_s / maxDur * 100) + '%' } });
        const keepItem = g.items.find((x) => x.id === keepId);
        const btn = h('button', { class: 'btn small', onclick: () => { keepId = it.id; paint(); } }, 'Keep this');
        const box = h('div', { class: 'pair stack' },
          h('div', { class: 'row' }, h('b', { style: { fontSize: '18px' } }, fmtTime(it.duration_s)),
            keepItem && it.id !== keepItem.id && Math.abs(it.duration_s - keepItem.duration_s) >= 0.5 ? h('span', { class: 'err small' }, `${it.duration_s > keepItem.duration_s ? '+' : '−'}${Math.abs(it.duration_s - keepItem.duration_s).toFixed(1)}s vs the suggested copy`) : null),
          canvas,
          h('div', { class: 'small' }, [it.album, (it.codec || '').toUpperCase(), it.bitrate ? `${it.bitrate} kbps` : '', fmtMB(it.size), `${it.plays} plays`].filter(Boolean).join(' · ')),
          it.keep ? h('div', { class: 'small ok' }, 'Suggested to keep (best quality, tags, plays)') : null,
          h('div', { class: 'row' }, h('button', { class: 'btn small', onclick: () => P.playQueue([asTrack(it)], 0, 'Check') }, 'Listen'), btn));
        boxes.push({ id: it.id, box, btn });
        card.append(box);
        api.audioPeaks(it.id, 0, 0, 160).then((p) => {
          const w = canvas.clientWidth || 400, hh = 48, dpr = devicePixelRatio || 1;
          canvas.width = w * dpr; canvas.height = hh * dpr;
          const c = canvas.getContext('2d'); c.scale(dpr, dpr); c.fillStyle = '#3dd6c4';
          const bw = w / p.points.length;
          p.points.forEach((v, i) => { const hh2 = Math.max(1, v * hh); c.fillRect(i * bw, (hh - hh2) / 2, Math.max(1, bw - 1), hh2); });
        }).catch(() => {});
      }
      paint();
      const trashBtn = h('button', { class: 'btn primary' }, 'Trash the others');
      trashBtn.onclick = guard(trashBtn, async () => { if (await trash(g.items.filter((i) => i.id !== keepId).map((i) => i.id))) card.remove(); });
      const both = h('button', { class: 'btn' }, 'Keep both');
      both.onclick = guard(both, async () => { await api.checkIgnore('duplicate', g.key); card.remove(); });
      card.append(h('div', { class: 'row' }, trashBtn, both));
      list.append(card);
    }
  } else {
    let filter = 'All';
    const chips = h('div', { class: 'chips' });
    const draw = () => {
      list.replaceChildren(...data.filter((i) => filter === 'All' || (i.detail || '').includes(filter)).slice(0, 400).map((i) => {
        const card = h('div', { class: 'card row' }, artImg(i.thumb, 80, 'art', 48),
          h('div', { class: 'grow' }, h('b', { class: 'ellipsis' }, i.title), h('div', { class: 'muted small ellipsis' }, [i.artist, i.album].filter(Boolean).join(' · ')),
            h('div', { class: 'small ' + (kind === 'unplayable' ? 'err' : 'muted') }, i.detail || '')),
          h('button', { class: 'btn small', onclick: () => P.playQueue([asTrack(i)], 0, 'Check') }, 'Listen'),
          h('a', { class: 'btn small', href: `#/tags/${i.id}` }, 'Edit tags'),
          (() => { const b = h('button', { class: 'btn small danger' }, 'Delete'); b.onclick = guard(b, async () => { if (await trash([i.id])) card.remove(); }); return b; })(),
          (() => { const b = h('button', { class: 'btn small' }, 'Ignore'); b.onclick = guard(b, async () => { await api.checkIgnore(kind === 'unplayable' ? 'unplayable' : 'missing', i.id); card.remove(); }); return b; })());
        return card;
      }));
    };
    if (kind === 'missing-tags') {
      for (const f of ['All', 'No album', 'No artist', 'No track number']) chips.append(h('button', { class: 'btn' + (f === 'All' ? ' sel' : ''), onclick: (e) => { filter = f; [...chips.children].forEach((c) => c.classList.remove('sel')); e.currentTarget.classList.add('sel'); draw(); } }, f));
      root.insertBefore(chips, list);
    }
    draw();
  }
  return root;
}
