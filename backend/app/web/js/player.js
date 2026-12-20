// The one player for the whole page: queue, play logging, ranks, Media Session (media keys) and saved state.
import { api, streamUrl, artUrl } from './api.js';

const audio = new Audio();
audio.preload = 'auto';
const bus = new EventTarget();
export const on = (ev, fn) => bus.addEventListener(ev, fn);
export const off = (ev, fn) => bus.removeEventListener(ev, fn);
const emit = (ev) => bus.dispatchEvent(new Event(ev));

export const state = {
  queue: [], index: -1, source: '', noLog: false, radio: null, ai: null, playing: false, ranks: new Map(), recent: [],
};
export const current = () => state.queue[state.index] || null;
export const getAudio = () => audio;

// crypto.randomUUID only exists on https or localhost; this page is usually plain http on the LAN
const uuid = () => (crypto.randomUUID ? crypto.randomUUID()
  : 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => { const r = Math.random() * 16 | 0; return (c === 'x' ? r : (r & 3) | 8).toString(16); }));

let startedAt = new Date().toISOString();
let listened = 0;
let playStart = null;
let pendingSeek = 0;
let loadedId = null;
let retried = false;

function flushListened() {
  if (playStart != null) { listened += (performance.now() - playStart) / 1000; playStart = performance.now(); }
}

function finishItem(reason) {
  try { finishItemInner(reason); } catch { listened = 0; }
}
function finishItemInner(reason) {
  const t = current();
  if (!t) return;
  flushListened();
  if (state.noLog) { listened = 0; return; }
  if (listened >= 1) {
    // AI search radio learns from real skips and finishes only (not songs that never started)
    if (state.ai && (reason === 'skipped' || reason === 'finished')) aiTell({ track_id: t.id, kind: reason === 'skipped' ? 'skip' : 'finish' });
    api.logPlay({
      client_id: uuid(), track_id: t.id, album_id: t.album_id || null, artist_id: t.artist_id || null,
      started_at: startedAt, listened_s: listened, length_s: t.duration_s || audio.duration || 0,
      end_reason: reason, context: 'user_collection', source: 'web',
    }).then(() => ensureRanks([t.id], true)).catch(() => {});
  }
  listened = 0;
}

// If a song does not start within a few seconds, find out why instead of sitting there silently.
let startTimer = null;
function watchStart(id) {
  clearTimeout(startTimer);
  startTimer = setTimeout(async () => {
    if (state.playing || current()?.id !== id) return;
    try {
      const r = await fetch(streamUrl(id), { headers: { Range: 'bytes=0-0' } });
      if (!r.ok) state.startProblem = (await r.json().catch(() => ({}))).detail || `the server answered ${r.status}`;
      else state.startProblem = 'the file is there but the player is not starting it (slow Plex?)';
    } catch (e) { state.startProblem = 'cannot reach the server'; }
    emit('error');
  }, 7000);
}

function loadCurrent(autoplay) {
  const t = current();
  if (!t) return;
  startedAt = new Date().toISOString();
  listened = 0;
  playStart = null;
  retried = false;
  audio.src = streamUrl(t.id);
  loadedId = t.id;
  if (autoplay) {
    audio.play().catch((e) => { if (e && e.name !== 'AbortError') { state.startProblem = `the browser would not start it (${e.name})`; emit('error'); } });
    watchStart(t.id);
  }
  const recent = [t, ...state.recent.filter((x) => x.id !== t.id)].slice(0, 20);
  state.recent = recent;
  ensureRanks([t.id]);
  updateMediaSession();
  save();
  emit('track');
  extendRadio();
}

export function playQueue(tracks, start = 0, source = '', opts = {}) {
  if (!tracks.length) return;
  finishItem('skipped');
  state.noLog = !!opts.noLog;   // listening-only queues (checking duplicates) must not count as likes or skips
  state.queue = tracks.slice();
  state.index = Math.min(Math.max(start, 0), tracks.length - 1);
  state.source = source;
  state.radio = null;
  if (state.ai) { state.ai = null; emit('ai'); }
  ensureRanks(tracks.slice(0, 100).map((t) => t.id));
  loadCurrent(true);
  emit('queue');
}
/** Radio: start from a song, album or artist; more songs are added by themselves as the queue runs low. */
export async function startRadio(kind, id) {
  const r = await api.radio(kind, id, 60);
  state.radio = { kind, id };
  playQueue(r.tracks, 0, r.title);
  state.radio = { kind, id };           // playQueue clears it for ordinary queues, so set it again
  return r;
}
/** AI search radio ("Logic and friends"): the server keeps the recipe; the card shows it and can change it while it plays.
 * Returns the server's answer; when the model is offline it may play the named artist's radio, or nothing. */
export async function startAiRadio(text) {
  const r = await api.aiRadio(text, 60);
  if (r.fallback && r.tracks?.length) {
    playQueue(r.tracks, 0, r.title);
    state.radio = { kind: r.fallback.kind, id: r.fallback.id };
  } else if (r.id && r.tracks?.length) {
    playQueue(r.tracks, 0, r.title);
    state.radio = { ai: r.id };
    state.ai = { id: r.id, text, card: r.card };
    emit('ai');
  }
  return r;
}
async function aiTell(body) {
  const ai = state.ai;
  if (!ai) return null;
  try {
    const r = await api.aiUpdate(ai.id, body);
    if (state.ai?.id === ai.id) { state.ai.card = r.card; state.ai.note = r.note || null; emit('ai'); }
    return r;
  } catch { return null; }
}
/** Move the recipe sliders or pick a preset. Applies to the next songs added. */
export const aiChange = (body) => aiTell(body);
export async function saveAiRadio() {
  if (!state.ai) throw new Error('no AI radio is playing');
  return api.aiSaveRadio(state.ai.id, state.queue.map((t) => t.id));
}
let extending = false;
async function extendRadio() {
  if (!state.radio || extending || state.queue.length - state.index > 6) return;
  extending = true;
  try {
    if (state.radio.ai) {
      const id = state.radio.ai;
      const r = await api.aiNext(id, 40, state.queue.map((t) => t.id));
      if (state.radio?.ai === id && r.tracks.length) addToQueue(r.tracks);
      if (state.ai?.id === id) { state.ai.card = r.card; emit('ai'); }
      return;
    }
    const r = await api.radio(state.radio.kind, state.radio.id, 40, state.queue.map((t) => t.id));
    if (state.radio && r.tracks.length) addToQueue(r.tracks);
  } catch (e) { /* try again on the next song */ } finally { extending = false; }
}
export function playNext(tracks) {
  if (!state.queue.length) return playQueue(tracks, 0, 'Queue');
  state.queue.splice(state.index + 1, 0, ...tracks);
  ensureRanks(tracks.map((t) => t.id)); save(); emit('queue');
}
export function addToQueue(tracks) {
  if (!state.queue.length) return playQueue(tracks, 0, 'Queue');
  state.queue.push(...tracks);
  ensureRanks(tracks.map((t) => t.id)); save(); emit('queue');
}
export function removeAt(i) {
  if (i < 0 || i >= state.queue.length) return;
  if (i === state.index) { jumpTo(i + 1 < state.queue.length ? i + 1 : i - 1, i); return; }
  state.queue.splice(i, 1);
  if (i < state.index) state.index--;
  save(); emit('queue');
}
/** Drag-and-drop in the queue: move one entry to a new spot, keeping the playing song playing. */
export function moveItem(from, to) {
  const n = state.queue.length;
  if (from === to || from < 0 || to < 0 || from >= n || to >= n) return;
  const playing = state.queue[state.index];
  const [t] = state.queue.splice(from, 1);
  state.queue.splice(to, 0, t);
  state.index = Math.max(0, state.queue.indexOf(playing));
  save(); emit('queue');
}
/** Jump to another queue entry. removeAfter: queue index to remove once we have left it. */
export function jumpTo(i, removeAfter) {
  if (i < 0 || i >= state.queue.length) { stop(); return; }
  finishItem('skipped');
  state.index = i;
  if (removeAfter != null) { state.queue.splice(removeAfter, 1); if (removeAfter < state.index) state.index--; }
  loadCurrent(true);
  emit('queue');
}
export function toggle() {
  if (!current()) return;
  if (audio.paused) {
    if (loadedId !== current().id) { loadCurrent(false); if (pendingSeek) audio.currentTime = pendingSeek; }
    audio.play().catch(() => {});
  } else audio.pause();
}
export function stop() { audio.pause(); audio.removeAttribute('src'); loadedId = null; emit('state'); }
export function next() {
  if (state.index + 1 < state.queue.length) jumpTo(state.index + 1); else { finishItem('finished'); stop(); }
}
export function previous() {
  if (audio.currentTime > 3 || state.index === 0) { audio.currentTime = 0; return; }
  jumpTo(state.index - 1);
}
// Jumps you make inside a song are sent to the server, so the trim tool can suggest cutting what you keep skipping.
export function seek(sec, learn = true) {
  const from = audio.currentTime, t = current();
  audio.currentTime = Math.max(0, sec);
  if (learn && t && !state.noLog && sec - from >= 8) api.logSeek({ track_id: t.id, from_s: from, to_s: sec });
}
export function setVolume(v) { audio.volume = v; localStorage.setItem('pmp_vol', String(v)); }
export const getVolume = () => audio.volume;
export function pauseForPreview() { if (!audio.paused) audio.pause(); }

let errorSkips = 0;
audio.addEventListener('playing', () => { errorSkips = 0; playStart = performance.now(); state.playing = true; emit('state'); });
audio.addEventListener('pause', () => { flushListened(); playStart = null; state.playing = false; save(); emit('state'); });
audio.addEventListener('ended', () => { finishItem('finished'); playStart = null; next(); });
audio.addEventListener('timeupdate', () => emit('time'));
audio.addEventListener('loadedmetadata', () => { if (pendingSeek) { audio.currentTime = pendingSeek; pendingSeek = 0; } emit('time'); });
audio.addEventListener('error', () => {
  const t = current();
  if (t && !retried && audio.error) { // one quiet retry: the first request can fail while Plex wakes up
    retried = true;
    const at = audio.currentTime || 0;
    audio.src = streamUrl(t.id) + '&r=1';
    if (at > 1) pendingSeek = at;
    audio.play().catch(() => {});
    return;
  }
  if (t && audio.error) api.logPlay({ client_id: uuid(), track_id: t.id, album_id: t.album_id || null, artist_id: t.artist_id || null,
    started_at: startedAt, listened_s: 0, length_s: t.duration_s || 0, end_reason: 'error', source: 'web' }).catch(() => {});
  // a song that will not load must not stop the queue: go on to the next one (but not forever)
  if (t && audio.error && errorSkips < 8 && state.index + 1 < state.queue.length) { errorSkips++; next(); return; }
  emit('error');
});

// ---- ranks (the emoji next to each song) ----
export async function ensureRanks(ids, force) {
  const need = ids.filter((id) => force || !state.ranks.has(id));
  if (!need.length) return;
  try {
    const r = await api.ranks(need.slice(0, 500));
    for (const [id, v] of Object.entries(r)) state.ranks.set(id, v);
    emit('ranks');
  } catch { /* offline or not signed in */ }
}
export async function setLike(id, kind) {
  const cur = state.ranks.get(id)?.manual;
  const like = kind === 'like' && cur !== 'like';
  const never = kind === 'never' && cur !== 'never';
  await api.feedback(id, like, never);
  if (like && state.ai) aiTell({ track_id: id, kind: 'heart' });
  await ensureRanks([id], true);
  if (never && current()?.id === id) next();
}

// ---- Media Session: media keys and the OS "now playing" widget ----
function updateMediaSession() {
  const t = current();
  if (!('mediaSession' in navigator) || !t) return;
  const art = artUrl(t.thumb, 512);
  navigator.mediaSession.metadata = new MediaMetadata({
    title: t.title, artist: t.artist || '', album: t.album || '', artwork: art ? [{ src: art, sizes: '512x512' }] : [],
  });
}
if ('mediaSession' in navigator) {
  const set = (a, f) => { try { navigator.mediaSession.setActionHandler(a, f); } catch { /* unsupported */ } };
  set('play', toggle); set('pause', toggle); set('nexttrack', next); set('previoustrack', previous);
  set('seekto', (d) => seek(d.seekTime, false));
}

// ---- saved state: what was playing comes back after a reload ----
function save() {
  try {
    localStorage.setItem('pmp_state', JSON.stringify({ queue: state.queue, index: state.index, source: state.source,
      pos: audio.currentTime || 0, recent: state.recent, radio: state.radio, ai: state.ai }));
  } catch { /* storage full */ }
}
setInterval(() => { if (!audio.paused) save(); }, 15000);
addEventListener('pagehide', () => { save(); finishItem('interrupted'); });

try {
  const s = JSON.parse(localStorage.getItem('pmp_state') || 'null');
  if (s && s.queue?.length) {
    state.queue = s.queue; state.index = Math.min(s.index || 0, s.queue.length - 1); state.source = s.source || '';
    state.recent = s.recent || []; pendingSeek = s.pos || 0;
    state.radio = s.radio || null; state.ai = s.ai || null;
    ensureRanks(state.queue.slice(0, 100).map((t) => t.id));
  }
  audio.volume = Number(localStorage.getItem('pmp_vol') ?? 1);
} catch { /* ignore */ }

// ---- keyboard ----
// Enter must never press a player button (play, skip...): after a click the button keeps focus, and Enter would press it again.
addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && e.target.closest?.('.playerbar, .fullplayer, .queue') && e.target.closest('button')) { e.preventDefault(); e.stopPropagation(); }
}, true);
// let go of a player button right after clicking it, so Enter or Space cannot press it a second time
addEventListener('click', (e) => { const b = e.target.closest?.('.playerbar button, .fullplayer button, .queue button'); if (b) b.blur(); }, true);
addEventListener('keydown', (e) => {
  const tag = (e.target.tagName || '').toLowerCase();
  if (['input', 'textarea', 'select'].includes(tag) || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.code === 'Space') { e.preventDefault(); toggle(); }
  else if (e.key === 'ArrowRight') seek(audio.currentTime + 10, false);
  else if (e.key === 'ArrowLeft') seek(audio.currentTime - 10, false);
  else if (e.key === 'n') next();
  else if (e.key === 'p') previous();
});

export function replaceTrack(nt, oldId) {
  const from = oldId || nt.id; // after a move Plex gives the song a new id
  state.queue = state.queue.map((t) => (t.id === from ? nt : t));
  save(); emit('queue'); emit('track');
}
