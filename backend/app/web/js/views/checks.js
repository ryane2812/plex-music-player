import { api } from '../api.js';
import { h, when } from '../ui.js';

export default async function () {
  const root = h('div', { class: 'stack' }, h('h2', null, 'Cleanup checks'),
    h('p', { class: 'muted' }, 'Reads your library and decodes every file to find problems. It never changes or moves anything.'));
  const box = h('div', { class: 'stack' });
  root.append(box);
  let alive = true, seen = null, attached = false;
  // the page is not on screen yet while this function runs, so only stop once it was shown and then left
  const gone = () => { if (root.isConnected) attached = true; return attached && !root.isConnected; };
  let prog = null;      // the scan's progress: answers at once
  let results = null;   // counts of duplicates etc.: slower, so they fill in when ready
  let resultsNote = 'Counting the results…';
  const n = (x) => Number(x || 0).toLocaleString();

  const paint = () => {
    if (!alive || gone()) { alive = false; return; }
    const s = prog;
    if (!s) { box.replaceChildren(h('p', { class: 'muted' }, 'Checking the scan status…')); return; }
    const frac = s.total ? Math.min(1, s.done / s.total) : 0;
    const card = h('div', { class: 'card stack' });
    if (s.running) {
      const stop = h('button', { class: 'btn', onclick: () => api.checkCancel() }, 'Stop');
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
      const have = results ? results.have_results : false;
      const start = h('button', { class: 'btn primary', onclick: async () => { try { await api.checkStart(); } catch (e) { prog = { ...prog, error: e.message }; } refresh(); } }, have ? 'Scan again' : 'Start scan');
      card.append(h('b', null, have ? 'Last scan finished ' + when(s.finished_at) : (results ? 'No scan yet' : 'Scan not running')), s.error ? h('span', { class: 'err' }, s.error) : null, start,
        have ? h('span', { class: 'muted small' }, 'Files already checked and unchanged are skipped, so a second scan is faster.') : null);
    }
    const r = results;
    const rows = r && r.have_results ? [
      ['duplicates', 'Duplicates', 'Same song more than once', r.duplicates],
      ['unplayable', "Won't play", 'Missing, empty or damaged files', r.unplayable],
      ['missing-tags', 'Missing tags', 'No album, artist or track number', r.missing_tags]].map(([k, t, d, c]) =>
      h('a', { href: `#/checks/${k}`, class: 'card row' }, h('div', { class: 'grow' }, h('b', null, t), h('div', { class: 'muted small' }, d)), h('b', { style: { fontSize: '20px' } }, c))) : [];
    box.replaceChildren(card, ...rows, !r && !s.running ? h('p', { class: 'muted small' }, resultsNote) : null);
  };

  // the numbers behind the three lists need database work, so they load on the side and never hold up the progress
  let loadingResults = false;
  const loadResults = async () => {
    if (loadingResults) return;
    loadingResults = true;
    try {
      results = await Promise.race([api.checkStatus(), new Promise((_, no) => setTimeout(() => no(new Error('The server is slow to answer')), 60000))]);
    } catch (e) { resultsNote = 'Could not count the results: ' + (e.message || e); }
    loadingResults = false;
    paint();
  };

  let wasRunning = null;
  const refresh = async () => {
    if (!alive || gone()) { alive = false; return; }
    try { prog = await api.checkProgress(); } catch (e) { prog = prog || { running: false, error: 'Could not reach the server: ' + (e.message || e), done: 0, total: 0, phase: '' }; }
    if (!prog.running && (wasRunning !== false || !results)) loadResults();
    wasRunning = prog.running;
    paint();
    setTimeout(refresh, prog.running ? 2000 : 5000);
  };
  paint();
  refresh();
  return root;
}
