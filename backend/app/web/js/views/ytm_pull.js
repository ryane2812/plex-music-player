import { icon } from '../icons.js';
import { api } from '../api.js';
import { h, toast, guard } from '../ui.js';

// Everything an artist has on YouTube Music that you do not have. Look first, then download what you tick.
export default async function ({ params: [name, id] }) {
  const root = h('div', { class: 'stack' }, h('h2', null, `Get everything missing: ${name}`),
    h('p', { class: 'muted small' }, 'Looks through all their albums and singles on YouTube Music, leaves out what you already have (your library, your old downloads, clean edits), and keeps one copy of each song, the explicit one when there are two. Nothing downloads until you press the button.'));
  const status = h('p', { class: 'muted' }, 'Looking…');
  const list = h('div', { class: 'stack' });
  const go = h('button', { class: 'btn primary', disabled: true }, 'Download');
  root.append(status, go, list);
  const picked = new Map();
  let attached = false;
  setTimeout(() => { attached = true; }, 500);
  const gone = () => attached && !root.isConnected;

  const draw = (s) => {
    if (s.error) { status.textContent = 'Problem: ' + s.error; return; }
    if (s.running) { status.textContent = `Looking through their releases… ${s.done} of ${s.total}`; return; }
    const sk = Object.entries(s.skipped || {}).map(([w, n]) => `${n} ${w}`).join(', ');
    status.textContent = s.tracks ? `${s.tracks} songs you do not have${sk ? ` (left out: ${sk})` : ''}.` : `Nothing missing.${sk ? ` Left out: ${sk}.` : ''}`;
    list.replaceChildren(...s.albums.map((a) => {
      if (!picked.has(a.album)) picked.set(a.album, true);
      const cb = h('input', { type: 'checkbox', checked: picked.get(a.album), onchange: (e) => { picked.set(a.album, e.target.checked); count(); } });
      return h('div', { class: 'card stack' }, h('label', { class: 'row' }, cb, h('b', { class: 'grow' }, a.album), h('span', { class: 'muted small' }, `${a.year || ''} · ${a.tracks.length} songs`)),
        h('div', { class: 'muted small' }, a.tracks.map((t, i) => [i ? ' · ' : '', t.explicit ? h('span', { class: 'flagmark', title: 'Explicit' }, icon('explicit', 16)) : null, t.title])));
    }));
    const count = () => {
      const n = s.albums.filter((a) => picked.get(a.album)).reduce((x, a) => x + a.tracks.length, 0);
      go.disabled = !n; go.textContent = `Download ${n} song${n === 1 ? '' : 's'}`;
    };
    count();
  };
  go.onclick = guard(go, async () => {
    const albums = [...picked].filter(([, v]) => v).map(([k]) => k);
    const r = await api.pullGo(albums);
    toast(`Queued ${r.queued} songs. Progress is in the Downloads panel on Discover.`);
    status.textContent = `Downloading ${r.queued} songs in the background (5 to 15 seconds apart). Watch progress on the Discover page.`;
    list.replaceChildren(); go.disabled = true;
  });
  const poll = async () => {
    if (gone()) return;
    try { const s = await api.pullStatus(); draw(s); if (s.running) setTimeout(poll, 1500); } catch (e) { status.textContent = e.message; }
  };
  const r = await api.pullPrepare(name, id);
  if (!r.started) toast('A look-up for another artist is still running; showing it.');
  poll();
  return root;
}
