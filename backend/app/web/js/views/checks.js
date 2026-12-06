import { api } from '../api.js';
import { h, when } from '../ui.js';

export default async function () {
  const root = h('div', { class: 'stack', style: { maxWidth: '720px' } }, h('h2', null, 'Cleanup checks'),
    h('p', { class: 'muted' }, 'Reads your library and decodes every file to find problems. It never changes or moves anything.'));
  const box = h('div', { class: 'stack' });
  root.append(box);
  box.append(h('p', { class: 'muted' }, 'Checking the scan status…'));
  let alive = true, seen = null;
  const draw = async () => { try { await drawNow(); } catch (e) {
    // never leave the page empty: say what went wrong and still offer the button
    box.replaceChildren(h('p', { class: 'err' }, 'Could not show the scan status: ' + (e.message || e)),
      h('button', { class: 'btn primary', onclick: async () => { try { await api.checkStart(); } catch (x) { /* shown on retry */ } draw(); } }, 'Start scan'));
  } };
  const drawNow = async () => {
    if (!alive || !root.isConnected) { alive = false; return; }
    let s;
    try { s = await api.checkStatus(); } catch (e) { box.replaceChildren(h('p', { class: 'err' }, e.message)); setTimeout(draw, 4000); return; }
    const frac = s.total ? Math.min(1, s.done / s.total) : 0;
    const card = h('div', { class: 'card stack' });
    if (s.running) {
      const stop = h('button', { class: 'btn', onclick: () => api.checkCancel() }, 'Stop');
      const n = (x) => Number(x || 0).toLocaleString();
      const pct = Math.round(frac * 100);
      // time left, from how fast it has gone since this page showed the phase
      const nowMs = Date.now();
      if (!seen || seen.phase !== s.phase || s.done < seen.done) seen = { phase: s.phase, done: s.done, at: nowMs };
      const perSec = nowMs - seen.at > 5000 ? (s.done - seen.done) / ((nowMs - seen.at) / 1000) : 0;
      const left = perSec > 0 && s.total > s.done ? (s.total - s.done) / perSec : 0;
      const eta = left ? ` · about ${left >= 3600 ? Math.floor(left / 3600) + ' h ' + Math.round((left % 3600) / 60) + ' min' : Math.max(1, Math.round(left / 60)) + ' min'} left` : '';
      card.append(h('b', null, s.phase),
        h('div', { style: { fontSize: '22px', fontWeight: '700' } }, `${n(s.done)} of ${n(s.total)} songs`, h('span', { class: 'muted', style: { fontSize: '14px', fontWeight: '400' } }, `  ${pct}%${eta}`)),
        h('div', { class: 'bar', style: { height: '14px' } }, h('div', { style: { width: (frac * 100) + '%' } })),
        h('span', { class: 'muted small' }, 'It keeps running on the server if you close this page.'), stop);
    } else {
      const start = h('button', { class: 'btn primary', onclick: async () => { await api.checkStart(); draw(); } }, s.have_results ? 'Scan again' : 'Start scan');
      card.append(h('b', null, s.have_results ? 'Last scan finished ' + when(s.finished_at) : 'No scan yet'), s.error ? h('span', { class: 'err' }, s.error) : null, start,
        s.have_results ? h('span', { class: 'muted small' }, 'Files already checked and unchanged are skipped, so a second scan is faster.') : null);
    }
    const rows = s.have_results ? [
      ['duplicates', 'Duplicates', 'Same song more than once', s.duplicates],
      ['unplayable', "Won't play", 'Missing, empty or damaged files', s.unplayable],
      ['missing-tags', 'Missing tags', 'No album, artist or track number', s.missing_tags]].map(([k, t, d, n]) =>
      h('a', { href: `#/checks/${k}`, class: 'card row' }, h('div', { class: 'grow' }, h('b', null, t), h('div', { class: 'muted small' }, d)), h('b', { style: { fontSize: '20px' } }, n))) : [];
    box.replaceChildren(card, ...rows);
    if (s.running) setTimeout(draw, 2000);
  };
  draw();
  return root;
}
