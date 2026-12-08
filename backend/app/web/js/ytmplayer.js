import { ytmPlayUrl } from './api.js';
import { h, toast } from './ui.js';
import { icon, setIcon } from './icons.js';
import { pauseForPreview, getAudio } from './player.js';

// Listening to YouTube Music songs is separate from the main queue: nothing is saved or logged.
// The bar sits just above the normal player bar on every page.
const ear = new Audio();
let earQueue = [];
let earAt = 0;
const fmt = (s) => (isFinite(s) ? `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}` : '0:00');
const art = h('img', { class: 'ear-art', referrerpolicy: 'no-referrer' });
const title = h('div', { class: 'ear-title ellipsis' });
const sub = h('div', { class: 'muted small ellipsis' });
const time = h('span', { class: 'muted small ear-time' }, '0:00');
const seek = h('input', { type: 'range', class: 'ear-seek', min: 0, max: 1000, value: 0 });
const earPlay = h('button', { class: 'ear-btn big', title: 'Play / pause', onclick: () => (ear.paused ? ear.play() : ear.pause()) }, icon('pause', 40));
export const earBar = h('div', { class: 'earbar', hidden: true },
  art, h('div', { class: 'ear-info' }, title, sub),
  h('button', { class: 'ear-btn', title: 'Previous', onclick: () => earGo(Math.max(0, earAt - 1)) }, icon('prev', 34)), earPlay,
  h('button', { class: 'ear-btn', title: 'Next', onclick: () => earGo(earAt + 1) }, icon('next', 34)),
  seek, time,
  h('button', { class: 'ear-btn', title: 'Close', onclick: () => earEnd() }, icon('close', 34)));
document.body.append(earBar);

function earEnd() { ear.pause(); ear.removeAttribute('src'); earQueue = []; earBar.hidden = true; document.body.classList.remove('ear-on'); }
function earGo(i) {
  if (i >= earQueue.length) return earEnd();
  earAt = i;
  const t = earQueue[i];
  pauseForPreview();
  ear.src = ytmPlayUrl(t.video_id);
  ear.play().catch(() => {});
  earBar.hidden = false;
  document.body.classList.add('ear-on');
  title.textContent = t.title;
  sub.textContent = [t.artist, earQueue.length > 1 ? `${i + 1} of ${earQueue.length}` : '', 'from YouTube Music'].filter(Boolean).join(' · ');
  if (t.thumb) { art.src = t.thumb; art.style.display = ''; } else art.style.display = 'none';
  seek.value = 0;
}
seek.addEventListener('input', () => { if (isFinite(ear.duration)) ear.currentTime = (seek.value / 1000) * ear.duration; });
ear.addEventListener('timeupdate', () => { if (isFinite(ear.duration) && ear.duration) { seek.value = (ear.currentTime / ear.duration) * 1000; time.textContent = `${fmt(ear.currentTime)} / ${fmt(ear.duration)}`; } });
ear.addEventListener('play', () => { setIcon(earPlay, 'pause', 40); });
ear.addEventListener('pause', () => { setIcon(earPlay, 'play', 40); });
ear.addEventListener('ended', () => earGo(earAt + 1));
ear.addEventListener('error', () => { if (!ear.src) return; toast(`Could not play "${earQueue[earAt]?.title}" from YouTube Music`, 'error'); earGo(earAt + 1); });
getAudio().addEventListener('play', () => { if (!ear.paused) ear.pause(); });

// Plays [{video_id, title, artist, thumb}] from the given position.
export function listen(tracks, start = 0) { earQueue = tracks; earGo(start); }
