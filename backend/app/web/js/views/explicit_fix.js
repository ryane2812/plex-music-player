import { api } from '../api.js';
import { h, toast, guard } from '../ui.js';

// Songs marked "needs explicit version": look first (nothing changes), then apply what you tick.
const WHAT = { trash: 'Trash this copy', replace: 'Get the explicit version', none: 'No explicit version found', error: 'Lookup failed' };

export default async function ({ params: [album] = [] }) {
  const root = h('div', { class: 'stack' }, h('h2', null, album ? 'Fix explicit versions: this album' : 'Fix explicit versions'),
    h('p', { class: 'muted small' }, 'For each song marked as needing the explicit version: if you already have another copy the marked one is trashed; otherwise the explicit version is downloaded next to it and then the marked one is trashed. Trashed files can be restored. Nothing happens until you press Apply.'));
  const status = h('p', { class: 'muted' });
  const list = h('div', { class: 'stack' });
  const bar = h('div', { class: 'row' });
  root.append(bar, status, list);
  const checks = new Map();
  let timer = null;
  let attached = false;
  setTimeout(() => { attached = true; }, 500);
  const gone = () => attached && !root.isConnected;

  const draw = (s) => {
    const items = s.items || [];
    status.textContent = s.running ? `Looking… ${s.done} of ${s.total} songs` : (items.length ? '' : (s.total === 0 ? 'No songs are marked as needing the explicit version.' : ''));
    const groups = new Map();
    for (const it of items) { const k = `${it.artist} — ${it.album || ''}`; (groups.get(k) || groups.set(k, []).get(k)).push(it); }
    list.replaceChildren(...[...groups].map(([k, its]) => h('div', { class: 'card stack' }, h('b', null, k),
      ...its.map((it) => {
        const ok = it.action === 'trash' || it.action === 'replace';
        if (ok && !checks.has(it.track_id)) checks.set(it.track_id, true);
        const cb = h('input', { type: 'checkbox', checked: ok && checks.get(it.track_id), disabled: !ok, onchange: (e) => checks.set(it.track_id, e.target.checked) });
        const detail = it.action === 'trash' ? `You already have it on "${it.keeper.album || 'another album'}"`
          : it.action === 'replace' ? `YouTube Music: ${it.ytm.title}${it.ytm.album ? ' · ' + it.ytm.album : ''}` : it.reason;
        return h('div', { class: 'row small' }, cb, h('span', { class: 'grow ellipsis' }, it.title), h('span', { class: ok ? 'ok' : 'muted' }, WHAT[it.action] || it.action), h('span', { class: 'muted ellipsis' }, detail));
      }))));
    const n = items.filter((i) => checks.get(i.track_id)).length;
    const none = items.filter((i) => i.action === 'none').length;
    apply.disabled = s.running || !n;
    apply.textContent = `Apply to ${n} song${n === 1 ? '' : 's'}`;
    if (!s.running && items.length) status.textContent = `${items.filter((i) => i.action === 'trash').length} to trash, ${items.filter((i) => i.action === 'replace').length} to download${none ? `, ${none} with no explicit version` : ''}.${s.error ? ' Problem: ' + s.error : ''}`;
  };
  const apply = h('button', { class: 'btn primary' }, 'Apply');
  apply.onclick = guard(apply, async () => {
    const ids = [...checks].filter(([, v]) => v).map(([k]) => k);
    const r = await api.explicitApply(ids);
    toast(`${r.trashed} trashed, ${r.queued} downloading${r.errors.length ? `, ${r.errors.length} problems: ${r.errors[0].error}` : ''}`);
    if (r.queued) status.textContent = 'Downloading the explicit versions. Each one replaces its marked copy as it finishes (see Discover for progress).';
    list.replaceChildren();
  });
  const rescan = h('button', { class: 'btn' }, 'Look again');
  rescan.onclick = guard(rescan, async () => { checks.clear(); await api.explicitPlan(album); poll(); });
  bar.append(rescan, apply);

  const poll = async () => {
    if (gone()) return;
    try { const s = await api.explicitStatus(); draw(s); if (s.running) timer = setTimeout(poll, 1500); } catch (e) { status.textContent = e.message; }
  };
  await api.explicitPlan(album);   // always look afresh, so what you apply is what is true now
  poll();
  return root;
}
