import { api } from '../api.js';
import { h, toast } from '../ui.js';
import { trackTable, collage, shuffle } from '../components.js';
import * as P from '../player.js';

export default async function () {
  const root = h('div');
  const prompt = h('textarea', { rows: 3, style: { width: '100%' }, placeholder: 'e.g. mostly Logic and Eminem, plus songs like those' });
  const len = h('input', { type: 'number', value: 40, min: 10, max: 100, style: { width: '80px' } });
  const status = h('p', { class: 'muted small' });
  const body = h('div');
  const go = h('button', { class: 'btn primary' }, 'Make playlist');

  const show = (r) => {
    const tracks = r.tracks;
    body.replaceChildren(h('div', { class: 'hero' }, collage(tracks.map((t) => t.thumb)),
      h('div', null, h('div', { style: { fontWeight: 600 } }, r.title),
        h('div', { class: 'muted small' }, `${tracks.length} songs · saved to Plex · ${r.matched.length ? 'focus: ' + r.matched.join(', ') : 'no artist in your request matched the library'}`),
        h('div', { class: 'row', style: { marginTop: '14px' } },
          h('button', { class: 'btn primary', onclick: () => P.playQueue(tracks, 0, r.title) }, '▶ Play'),
          h('button', { class: 'btn', onclick: () => P.playQueue(shuffle(tracks), 0, r.title) }, 'Shuffle')))),
      trackTable(tracks, { source: r.title, art: true }));
  };

  async function poll() {
    for (let i = 0; i < 150; i++) {
      const r = await api.aiPlaylistStatus();
      if (!r.running) {
        go.disabled = false;
        if (r.error) { status.textContent = `Failed: ${r.error}`; return; }
        if (r.result) { status.textContent = 'Done.'; show(r.result); }
        return;
      }
      status.textContent = 'Working. This can take a minute or two…';
      await new Promise((res) => setTimeout(res, 4000));
    }
  }
  go.onclick = async () => {
    if (prompt.value.trim().length < 3) { toast('Say what you want first.', 'error'); return; }
    try {
      go.disabled = true; body.replaceChildren();
      const r = await api.aiPlaylistStart(prompt.value.trim(), Number(len.value) || 40);
      if (!r.started) toast('One is already being made. Showing it when done.');
      poll();
    } catch (e) { go.disabled = false; toast(e.message, 'error'); }
  };

  root.append(h('h2', null, 'AI playlist'),
    h('p', { class: 'muted small' }, 'Name the artists you want and how much of them, and what the rest should sound like. Artists named here that are in your library become the focus; the AI fills in similar songs. It is saved as a Plex playlist, so it also shows on your phone and in the car.'),
    prompt, h('div', { class: 'row', style: { marginTop: '8px' } }, h('span', { class: 'muted small' }, 'Songs:'), len, go), status, body);
  const cur = await api.aiPlaylistStatus().catch(() => null);
  if (cur?.running) { go.disabled = true; poll(); } else if (cur?.result) show(cur.result);
  return root;
}
