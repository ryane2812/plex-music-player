import { icon } from '../icons.js';
import { api } from '../api.js';
import { h } from '../ui.js';

// Every song downloaded through Prex (Discover, Get missing music, explicit fixes), newest first.
export default async function () {
  const root = h('div', { class: 'stack' }, h('h2', null, 'Download history'));
  const live = h('div', { class: 'stack' });
  const list = h('div');
  const search = h('input', { type: 'search', placeholder: 'Filter by song, artist or album', style: { maxWidth: 'none', flex: '1' } });
  const chips = h('div', { class: 'chips' });
  let filter = 'all', rows = [];
  const when = (s) => { const d = new Date(s); return isNaN(d) ? s : d.toLocaleString([], { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }); };
  const draw = () => {
    const q = search.value.trim().toLowerCase();
    const shown = rows.filter((r) => (filter === 'all' || r.status === filter) && (!q || `${r.title} ${r.artist} ${r.album}`.toLowerCase().includes(q)));
    const day = new Map();
    for (const r of shown) { const k = (r.at || '').slice(0, 10); (day.get(k) || day.set(k, []).get(k)).push(r); }
    list.replaceChildren(...(shown.length ? [...day].map(([k, rs]) => h('div', { class: 'stack' }, h('b', null, `${new Date(k + 'T00:00').toLocaleDateString([], { weekday: 'long', month: 'long', day: 'numeric' })} (${rs.length})`),
      ...rs.map((r) => h('div', { class: 'row small' },
        h('span', { class: 'muted', style: { width: '5.5em' } }, new Date(r.at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })),
        h('span', { class: 'grow ellipsis' }, r.status === 'failed' ? h('span', { class: 'flagmark', title: 'Failed' }, icon('warning', 18, false, true)) : null, h('b', null, r.title), ' ', h('span', { class: 'muted' }, [r.artist, r.album].filter(Boolean).join(' · '))),
        h('span', { class: r.status === 'failed' ? 'err' : 'muted ellipsis', title: r.source || '' }, r.status === 'failed' ? r.note : [r.note, r.source].filter(Boolean).join(' · ')))))) : [h('p', { class: 'muted' }, rows.length ? 'Nothing matches.' : 'Nothing has been downloaded through Prex yet.')]));
  };
  for (const [k, l] of [['all', 'All'], ['downloaded', 'Downloaded'], ['failed', 'Failed']])
    chips.append(h('button', { class: 'btn' + (k === 'all' ? ' sel' : ''), onclick: (e) => { filter = k; [...chips.children].forEach((c) => c.classList.remove('sel')); e.currentTarget.classList.add('sel'); draw(); } }, l));
  search.oninput = draw;
  const load = async () => {
    rows = await api.ytmHistory();
    const jobs = (await api.ytmJobs().catch(() => [])).filter((j) => j.state === 'queued' || j.state === 'downloading');
    live.replaceChildren(...jobs.map((j) => h('div', { class: 'card row small' }, h('b', { class: 'grow ellipsis' }, j.title), h('span', { class: 'muted' }, `${j.state}: ${j.done} of ${j.total}`))));
    draw();
    if (jobs.length && root.isConnected) setTimeout(() => { if (root.isConnected) load(); }, 5000);
  };
  root.append(live, h('div', { class: 'row' }, chips, search), list);
  await load();
  return root;
}
