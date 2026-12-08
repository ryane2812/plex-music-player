import { api } from '../api.js';
import { iconLabel } from '../icons.js';
import { h, backupBox, toast, guard, fmtTime, fmtPrecise } from '../ui.js';
import * as Pv from '../preview.js';
import * as P from '../player.js';

const EDGE = 7;

export default async function ({ params: [id] }) {
  const [track, an] = await Promise.all([api.track(id), api.audioAnalyze(id)]);
  const dur = an.duration_s;
  let cuts = [];            // [{start,end}] to remove
  let vs = 0, ve = dur;     // visible window
  let peaks = [];
  let snapOn = true;
  let sel = -1;
  let playhead = null;

  const root = h('div', { class: 'stack' },
    h('a', { href: 'javascript:history.back()', class: 'muted' }, '‹ Back'),
    h('h2', null, `Trim: ${track.title}`),
    h('p', { class: 'muted' }, 'Drag on the waveform to mark a part to remove. Drag the red edges to adjust. Scroll to zoom, hold Shift and scroll (or drag with the right button) to move. Edges snap to the quietest spot nearby.'));
  if (!an.writable) root.append(h('p', { class: 'err' }, 'This file is read-only for the backend, so it cannot be trimmed.'));

  const canvas = h('canvas', { class: 'trim' });
  const info = h('div', { class: 'muted small' });
  const list = h('div', { class: 'stack' });
  const sugBox = h('div', { class: 'stack' });
  const result = h('p', { class: 'ok' });
  const fit = h('button', { class: 'btn small' }, 'Show whole song');

  const px = (t) => (t - vs) / (ve - vs) * canvas.clientWidth;
  const tm = (x) => vs + x / canvas.clientWidth * (ve - vs);
  const clampT = (t) => Math.min(dur, Math.max(0, t));

  let fetchTimer = null, fetchSeq = 0;
  function loadPeaks() {
    clearTimeout(fetchTimer);
    fetchTimer = setTimeout(async () => {
      const seq = ++fetchSeq;
      try { const r = await api.audioPeaks(id, vs, ve, Math.min(1600, Math.max(300, canvas.clientWidth))); if (seq === fetchSeq) { peaks = r.points; draw(); } } catch { /* ignore */ }
    }, 150);
  }

  function draw() {
    const w = canvas.clientWidth, hh = canvas.clientHeight, dpr = devicePixelRatio || 1;
    if (!w) return;
    if (canvas.width !== w * dpr) { canvas.width = w * dpr; canvas.height = hh * dpr; }
    const c = canvas.getContext('2d'); c.setTransform(dpr, 0, 0, dpr, 0, 0); c.clearRect(0, 0, w, hh);
    c.fillStyle = '#3dd6c4';
    const bw = w / Math.max(1, peaks.length);
    peaks.forEach((v, i) => { const y = Math.max(1, v * hh * 0.9); c.fillRect(i * bw, (hh - y) / 2, Math.max(1, bw - 0.5), y); });
    cuts.forEach((k, i) => {
      const a = px(k.start), b = px(k.end);
      c.fillStyle = i === sel ? 'rgba(255,90,90,.45)' : 'rgba(255,90,90,.3)'; c.fillRect(a, 0, b - a, hh);
      c.fillStyle = '#ff5a5a'; c.fillRect(a - 1.5, 0, 3, hh); c.fillRect(b - 1.5, 0, 3, hh);
    });
    // time ruler
    c.fillStyle = 'rgba(255,255,255,.55)'; c.font = '11px system-ui';
    const span = ve - vs, step = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120].find((s) => span / s <= 10) || 120;
    for (let t = Math.ceil(vs / step) * step; t < ve; t += step) { const x = px(t); c.fillRect(x, 0, 1, 6); c.fillText(fmtPrecise(t), x + 3, 14); }
    if (playhead != null && playhead >= vs && playhead <= ve) { c.fillStyle = '#fff'; c.fillRect(px(playhead) - 1, 0, 2, hh); }
    info.textContent = `Showing ${fmtPrecise(vs)} – ${fmtPrecise(ve)} of ${fmtTime(dur)}`;
  }

  function merge() {
    cuts.sort((a, b) => a.start - b.start);
    const out = [];
    for (const k of cuts) { const l = out[out.length - 1]; if (l && k.start <= l.end) l.end = Math.max(l.end, k.end); else out.push({ ...k }); }
    cuts = out; sel = -1;
  }
  const keepRanges = () => { const r = []; let p = 0; for (const k of cuts) { if (k.start > p) r.push([p, k.start]); p = k.end; } if (p < dur) r.push([p, dur]); return r; };
  const newDur = () => keepRanges().reduce((s, [a, b]) => s + (b - a), 0);

  function drawList() {
    list.replaceChildren(...cuts.map((k, i) => {
      const rm = h('button', { class: 'btn small', onclick: () => { cuts.splice(i, 1); drawList(); draw(); } }, 'Remove cut');
      const hear = h('button', { class: 'btn small', onclick: () => previewAround([k]) }, 'Hear this cut');
      const zoom = h('button', { class: 'btn small', onclick: () => { const m = (k.end - k.start) * 0.5 + 1; vs = clampT(k.start - m); ve = clampT(k.end + m); loadPeaks(); draw(); } }, 'Zoom to it');
      return h('div', { class: 'card row' }, h('b', { class: 'grow' }, `${fmtPrecise(k.start)} → ${fmtPrecise(k.end)}  (${(k.end - k.start).toFixed(1)}s)`), zoom, hear, rm);
    }), cuts.length ? h('div', { class: 'muted small' }, `Result will be ${fmtTime(newDur())} (was ${fmtTime(dur)}).`) : h('p', { class: 'muted small' }, 'No cuts yet.'));
    applyBtn.disabled = !cuts.length || !an.writable;
  }

  async function snap(t, edge) { // snap to the quietest nearby spot, wider when zoomed out
    if (!snapOn) return t;
    const win = Math.min(1.5, Math.max(0.15, (ve - vs) / 40));
    const near = Math.max(win, 12 * (ve - vs) / canvas.clientWidth); // let go this close to either end of the song: take the end itself
    if (t <= near) return 0;
    if (t >= dur - near) return dur;
    try { return clampT(await api.audioSnap(id, t, win)); } catch { return t; }
  }

  // mouse
  let drag = null;
  const hit = (x) => {
    for (let i = 0; i < cuts.length; i++) {
      if (Math.abs(x - px(cuts[i].start)) <= EDGE) return { i, edge: 'start' };
      if (Math.abs(x - px(cuts[i].end)) <= EDGE) return { i, edge: 'end' };
    }
    for (let i = 0; i < cuts.length; i++) if (x > px(cuts[i].start) && x < px(cuts[i].end)) return { i, edge: 'body' };
    return null;
  };
  canvas.addEventListener('contextmenu', (e) => e.preventDefault());
  canvas.addEventListener('pointerdown', (e) => {
    canvas.setPointerCapture(e.pointerId);
    const x = e.offsetX;
    if (e.button === 2 || e.shiftKey) { drag = { mode: 'pan', x0: e.clientX, vs0: vs, ve0: ve }; return; }
    const hh = hit(x);
    if (hh && hh.edge !== 'body') drag = { mode: 'edge', ...hh };
    else if (hh) { sel = hh.i; drag = { mode: 'move', i: hh.i, t0: tm(x), s0: cuts[hh.i].start, e0: cuts[hh.i].end }; }
    else { const t = tm(x); cuts.push({ start: t, end: t }); drag = { mode: 'edge', i: cuts.length - 1, edge: 'end', fresh: true, t0: t }; }
    draw();
  });
  canvas.addEventListener('pointermove', (e) => {
    const x = e.offsetX;
    if (!drag) { const hh = hit(x); canvas.style.cursor = hh ? (hh.edge === 'body' ? 'grab' : 'ew-resize') : 'crosshair'; return; }
    if (drag.mode === 'pan') {
      const dt = -(e.clientX - drag.x0) / canvas.clientWidth * (drag.ve0 - drag.vs0);
      const len = drag.ve0 - drag.vs0; vs = Math.min(dur - len, Math.max(0, drag.vs0 + dt)); ve = vs + len; draw(); loadPeaks(); return;
    }
    const t = clampT(tm(x)), k = cuts[drag.i];
    if (drag.mode === 'edge') {
      if (drag.fresh) { k.start = Math.min(drag.t0, t); k.end = Math.max(drag.t0, t); }
      else k[drag.edge] = t;
    } else if (drag.mode === 'move') {
      const len = drag.e0 - drag.s0; const s = Math.min(dur - len, Math.max(0, drag.s0 + (t - drag.t0))); k.start = s; k.end = s + len;
    }
    draw();
  });
  canvas.addEventListener('pointerup', async () => {
    if (!drag) return;
    const d = drag; drag = null;
    if (d.mode === 'pan') return;
    const k = cuts[d.i];
    if (k.start > k.end) [k.start, k.end] = [k.end, k.start];
    if (k.end - k.start < 0.05) { cuts.splice(d.i, 1); drawList(); draw(); return; }
    const before = { ...k };
    if (d.mode === 'edge') {
      if (d.fresh) { k.start = await snap(k.start); k.end = await snap(k.end); } else k[d.edge] = await snap(k[d.edge]);
    } else if (d.mode === 'move') { k.start = await snap(k.start); k.end = await snap(k.end); }
    if (k.end - k.start < 0.05) { k.start = before.start; k.end = before.end; } // snapping must not collapse a cut
    merge(); drawList(); draw();
  });
  canvas.addEventListener('wheel', (e) => {
    e.preventDefault();
    const t = tm(e.offsetX), len = ve - vs;
    if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
      const d = (e.deltaX || e.deltaY) / canvas.clientWidth * len; vs = Math.min(dur - len, Math.max(0, vs + d)); ve = vs + len;
    } else {
      const f = e.deltaY > 0 ? 1.25 : 0.8, nl = Math.min(dur, Math.max(0.5, len * f));
      const r = (t - vs) / len; vs = Math.max(0, Math.min(dur - nl, t - r * nl)); ve = vs + nl;
    }
    draw(); loadPeaks();
  }, { passive: false });
  fit.onclick = () => { vs = 0; ve = dur; loadPeaks(); draw(); };
  addEventListener('resize', () => { if (canvas.isConnected) { draw(); loadPeaks(); } });

  // preview
  let previewTimer = null;
  const stopTimer = () => { clearInterval(previewTimer); playhead = null; draw(); };
  function previewAround(list) {
    const rs = [];
    for (const k of list) { rs.push([Math.max(0, k.start - 4), k.start]); rs.push([k.end, Math.min(dur, k.end + 4)]); }
    Pv.playRanges(id, rs, stopTimer);
    clearInterval(previewTimer); previewTimer = setInterval(() => { playhead = Pv.previewTime(); draw(); }, 100);
  }
  const prevBtn = h('button', { class: 'btn primary', onclick: () => cuts.length ? previewAround(cuts) : toast('Mark a cut first.') }, iconLabel('play', 'Hear result around the cuts'));
  const stopBtn = h('button', { class: 'btn', onclick: () => Pv.stopPreview() }, iconLabel('stop', 'Stop'));
  const playSong = h('button', { class: 'btn', onclick: () => { Pv.playRanges(id, [[vs, ve]], stopTimer); clearInterval(previewTimer); previewTimer = setInterval(() => { playhead = Pv.previewTime(); draw(); }, 100); } }, iconLabel('play', 'Play this view'));
  const snapBox = h('input', { type: 'checkbox', checked: true, onchange: (e) => { snapOn = e.target.checked; } });

  // suggestions
  if (an.suggestions?.length) {
    sugBox.append(h('h3', null, 'Suggestions'));
    for (const s of an.suggestions) {
      const add = h('button', { class: 'btn small', onclick: () => { cuts.push({ start: s.start, end: s.end }); merge(); drawList(); draw(); } }, 'Cut this');
      const hear = h('button', { class: 'btn small', onclick: () => previewAround([s]) }, 'Hear around it');
      sugBox.append(h('div', { class: 'card row' }, h('div', { class: 'grow' }, h('b', null, `${fmtPrecise(s.start)} → ${fmtPrecise(s.end)}`), h('div', { class: 'muted small' }, s.reason)), hear, add));
    }
  }

  const backup = backupBox();
  const applyBtn = h('button', { class: 'btn primary', disabled: true }, 'Trim the file');
  applyBtn.onclick = guard(applyBtn, async () => {
    if (!backup.checked) { toast('Tick the backup box first.', 'error'); return; }
    Pv.stopPreview();
    const r = await api.audioEdit(id, keepRanges(), true);
    result.replaceChildren(`Done: ${fmtTime(r.old_duration)} → ${fmtTime(r.new_duration)}. Plex is rescanning. The original is in the trash and can be restored from Changes. `,
      h('button', { class: 'btn small', onclick: async () => { await api.audioUndo(r.edit_id); result.textContent = 'Original restored.'; } }, 'Undo'));
    api.refreshLibrary().catch(() => {});
    cuts = []; drawList(); draw();
  });

  // ---- split this file into separate songs ----
  const parseT = (v) => { const m = String(v).trim().split(':').map(Number); if (!m.length || m.some((x) => Number.isNaN(x))) return null; return m.reduce((a, x) => a * 60 + x, 0); };
  let points = [];          // split times in seconds
  let titles = {};          // part index -> title
  const splitList = h('div', { class: 'stack' });
  const splitInput = h('input', { type: 'text', placeholder: 'm:ss', style: { width: '90px' } });
  const splitResult = h('p', { class: 'ok' });
  const partsOf = () => { const b = [0, ...points, dur]; return b.slice(0, -1).map((a, i) => ({ start: a, end: b[i + 1] })); };
  const drawSplit = () => {
    const parts = partsOf();
    splitList.replaceChildren(...parts.map((p, i) => {
      const t = h('input', { type: 'text', value: titles[i] ?? `${track.title} (part ${i + 1})`, style: { flex: '1' },
        oninput: (e) => { titles[i] = e.target.value; } });
      return h('div', { class: 'row' }, h('span', { class: 'muted small', style: { width: '120px' } }, `${i + 1}.  ${fmtTime(p.start)} – ${fmtTime(p.end)}`), t,
        i > 0 ? h('button', { class: 'btn small', onclick: () => { points.splice(i - 1, 1); titles = {}; drawSplit(); } }, 'Remove split') : null);
    }));
  };
  const addPoint = () => {
    const t = parseT(splitInput.value);
    if (t == null || t < 1 || t > dur - 1) { toast('Type a time inside the song, like 3:45.', 'error'); return; }
    points.push(t); points.sort((a, b) => a - b); splitInput.value = ''; titles = {}; drawSplit();
  };
  const splitBackup = backupBox();
  const splitBtn = h('button', { class: 'btn primary' }, 'Split into separate songs');
  splitBtn.onclick = guard(splitBtn, async () => {
    if (!points.length) { toast('Add at least one split time first.', 'error'); return; }
    if (!splitBackup.checked) { toast('Tick the backup box first.', 'error'); return; }
    const parts = partsOf().map((p, i) => ({ ...p, title: (titles[i] ?? `${track.title} (part ${i + 1})`).trim(), tracknumber: i + 1 }));
    const r = await api.audioSplit(id, parts, true);
    splitResult.replaceChildren(`Done: ${r.files.length} songs made next to the original. Plex is rescanning. The original is in the trash. `,
      h('button', { class: 'btn small', onclick: async () => { await api.audioSplitUndo(r.split_id); splitResult.textContent = 'Original restored and the new songs removed.'; } }, 'Undo'));
    api.refreshLibrary().catch(() => {});
    points = []; titles = {}; drawSplit();
  });
  const splitCard = h('div', { class: 'card stack' },
    h('h3', null, 'Split into separate songs'),
    h('p', { class: 'muted small' }, 'For a mix, a medley, or a file with a hidden track. Type the times where a new song starts. Each part is saved next to the original, numbered in order. Edit the titles below.'),
    h('div', { class: 'row' }, splitInput, h('button', { class: 'btn', onclick: addPoint }, 'Add split time')),
    splitList,
    h('label', { class: 'row' }, splitBackup, 'I have backed up my music folder'), splitBtn, splitResult);
  splitInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') addPoint(); });
  drawSplit();

  root.append(h('div', { class: 'row wrap' }, prevBtn, stopBtn, playSong, fit, h('label', { class: 'row' }, snapBox, 'Snap to quiet spot')),
    canvas, info, list, sugBox,
    h('label', { class: 'row' }, backup, 'I have backed up my music folder'), applyBtn, result, splitCard);
  drawList();
  requestAnimationFrame(() => { draw(); loadPeaks(); });
  new MutationObserver(() => { if (!root.isConnected) { clearInterval(previewTimer); Pv.stopPreview(); } }).observe(document.body, { childList: true, subtree: true });
  return root;
}
