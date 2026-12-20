// The full-screen player: big cover, big waveform, controls and the queue (drag to reorder).
import { api } from './api.js';
import { h, fmtTime, toast } from './ui.js';
import * as P from './player.js';
import { artImg, trackMenu, pinnedButtons } from './components.js';
import { icon, setIcon } from './icons.js';

let overlay = null;

export function closeFullPlayer() { if (overlay) { overlay.cleanup(); overlay.el.remove(); overlay = null; } }

export function openFullPlayer(renderQueue) {
  if (overlay || !P.current()) return;
  const cover = h('div', { class: 'fp-cover' });
  const title = h('div', { class: 'fp-title' });
  const sub = h('div', { class: 'fp-sub' });
  const wave = h('canvas', { class: 'fp-wave' });
  const tcur = h('span', { class: 't' }, '0:00'), tend = h('span', { class: 't' }, '0:00');
  const playBtn = h('button', { class: 'play ic', onclick: P.toggle, title: 'Play / pause' }, icon('play', 72));
  const controls = h('div', { class: 'controls' },
    h('button', { class: 'icon ic', onclick: P.previous, title: 'Previous' }, icon('prev', 52)), playBtn,
    h('button', { class: 'icon ic', onclick: P.next, title: 'Next' }, icon('next', 52)));
  const like = h('button', { class: 'btn', onclick: () => { const t = P.current(); if (t) P.setLike(t.id, 'like').then(() => toast(P.state.ranks.get(t.id)?.manual === 'like' ? 'Marked: really like' : 'Like removed')); } });
  const never = h('button', { class: 'btn', onclick: () => { const t = P.current(); if (t) P.setLike(t.id, 'never').then(() => toast(P.state.ranks.get(t.id)?.manual === 'never' ? 'Marked: never again' : 'Never again removed')); } });
  const queue = h('div', { class: 'queue fp-queue' });
  const pins = h('div', { class: 'row', style: { justifyContent: 'center', flexWrap: 'wrap' } });
  const close = h('button', { class: 'icon ic fp-close', title: 'Close (Esc)', onclick: closeFullPlayer }, icon('close', 36));
  const el = h('div', { class: 'fullplayer' }, close,
    h('div', { class: 'fp-main' }, cover, title, sub, h('div', { class: 'seek fp-seek' }, tcur, wave, tend), controls, pins, h('div', { class: 'row', style: { justifyContent: 'center' } }, like, never,
      h('button', { class: 'icon ic', title: 'More: add to playlist, go to album, flag, edit…', onclick: (e) => { e.stopPropagation(); const t = P.current(); if (t) { const r = e.currentTarget.getBoundingClientRect(); trackMenu(t, r.left - 100, r.top - 8, undefined, true); } } }, icon('more', 32)))),
    queue);

  let points = [], waveFor = null;
  const draw = () => {
    const dpr = devicePixelRatio || 1, w = wave.clientWidth, hh = wave.clientHeight;
    if (!w) return;
    wave.width = w * dpr; wave.height = hh * dpr;
    const g = wave.getContext('2d'); g.scale(dpr, dpr);
    const a = P.getAudio(), dur = a.duration && isFinite(a.duration) ? a.duration : (P.current()?.duration_s || 0);
    const frac = dur ? Math.min(1, a.currentTime / dur) : 0;
    const style = getComputedStyle(document.documentElement), acc = g.createLinearGradient(0, 0, w, 0);
    acc.addColorStop(0, style.getPropertyValue('--accent').trim()); acc.addColorStop(1, style.getPropertyValue('--accent2').trim());
    if (points.length > 8) {
      const bw = w / points.length;
      points.forEach((p, i) => { const hgt = Math.max(2, p * hh); g.fillStyle = (i + 0.5) / points.length <= frac ? acc : '#5b6577'; g.fillRect(i * bw, (hh - hgt) / 2, Math.max(1, bw - 1), hgt); });
    } else { g.fillStyle = '#5b6577'; g.fillRect(0, hh / 2 - 2, w, 4); g.fillStyle = acc; g.fillRect(0, hh / 2 - 2, w * frac, 4); }
  };
  wave.addEventListener('click', (e) => {
    const a = P.getAudio(), dur = a.duration && isFinite(a.duration) ? a.duration : (P.current()?.duration_s || 0), r = wave.getBoundingClientRect();
    if (dur) P.seek(((e.clientX - r.left) / r.width) * dur);
  });
  const paintLike = () => {
    const t = P.current(), m = t ? P.state.ranks.get(t.id)?.manual : null;
    like.replaceChildren(icon('heart', 28, m === 'like'), 'Really like'); like.classList.toggle('sel', m === 'like');
    never.replaceChildren(icon('block', 28, m === 'never'), 'Never again'); never.classList.toggle('sel', m === 'never');
  };
  const refresh = async () => {
    if (!overlay) return;
    const t = P.current();
    if (!t) { closeFullPlayer(); return; }
    cover.replaceChildren(t.thumb ? artImg(t.thumb, 600, 'fp-art') : h('div', { class: 'ph fp-art' }));
    title.textContent = t.title;
    const link = (href, text) => h('a', { href, onclick: closeFullPlayer }, text);
    sub.replaceChildren(t.artist_id ? link(`#/artist/${t.artist_id}`, t.artist) : (t.artist || ''), t.album ? ' · ' : '', t.album_id ? link(`#/album/${t.album_id}`, t.album) : (t.album || ''));
    tend.textContent = fmtTime(t.duration_s);
    paintLike();
    pins.replaceChildren(...pinnedButtons(t, closeFullPlayer));
    if (waveFor !== t.id) {
      waveFor = t.id; points = [];
      try { const p = await api.waveform(t.id, 300); if (waveFor === t.id) points = p; } catch { /* no waveform */ }
    }
    draw();
  };
  const onTrack = () => { refresh(); renderQueue(queue); };
  const onState = () => setIcon(playBtn, P.state.playing ? 'pause' : 'play', 72);
  const onTime = () => { tcur.textContent = fmtTime(P.getAudio().currentTime); draw(); };
  const onQueue = () => renderQueue(queue);
  P.on('ai', onQueue);
  const onKey = (e) => { if (e.key === 'Escape') closeFullPlayer(); };
  P.on('track', onTrack); P.on('queue', onQueue); P.on('state', onState); P.on('time', onTime); P.on('ranks', paintLike);
  addEventListener('keydown', onKey); addEventListener('resize', draw); addEventListener('pinschange', refresh);
  document.body.append(el);
  overlay = { el, cleanup: () => {
    for (const [ev, fn] of [['ai', onQueue], ['track', onTrack], ['queue', onQueue], ['state', onState], ['time', onTime], ['ranks', paintLike]]) P.off(ev, fn);
    removeEventListener('keydown', onKey); removeEventListener('resize', draw); removeEventListener('pinschange', refresh); overlay.dead = true;
  } };
  onState(); refresh(); renderQueue(queue);
}
