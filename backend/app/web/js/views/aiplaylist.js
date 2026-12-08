import { api } from '../api.js';
import { icon, iconLabel } from '../icons.js';
import { h, toast } from '../ui.js';
import { trackTable, collage, shuffle } from '../components.js';
import * as P from '../player.js';
import { activityPanel } from '../activity.js';

// "Save for the day": kept on the server, so it is on Home here, on the phone and on the TV until midnight
async function saveDay(r) {
  try { await api.saveDayPlaylist(r.title, r.tracks); } catch (e) { toast(`Could not save it for today: ${e.message}`, 'error'); return false; }
  window.dispatchEvent(new Event('aidaychange'));
  return true;
}

export async function getDays() {
  try {   // one saved in this browser by an older version moves to the server
    const old = JSON.parse(localStorage.getItem('pmp_ai_day') || 'null');
    if (old?.tracks?.length && old.date === new Date().toLocaleDateString('en-CA')) await api.saveDayPlaylist(old.title, old.tracks);
    localStorage.removeItem('pmp_ai_day');
  } catch (e) {}
  return api.dayPlaylists().catch(() => []);
}

/** The AI playlist maker. `compact` is the version that sits on the Home screen. */
export async function aiPanel(compact = false) {
  const root = h('div');
  const prompt = h('textarea', { rows: 3, style: { width: '100%' }, placeholder: 'e.g. mostly Logic and Eminem, plus songs like those' });
  const len = h('input', { type: 'number', value: 40, min: 10, max: 100, style: { width: '80px' } });
  const variety = h('input', { type: 'range', min: 0, max: 100, value: 50, style: { width: '220px' } });
  const status = h('p', { class: 'muted small' });
  const bar = h('div', { style: { height: '100%', width: '0%', background: 'var(--accent, #2dd4bf)', borderRadius: '6px', transition: 'width .6s' } });
  const barBox = h('div', { style: { display: 'none', height: '10px', background: 'rgba(128,128,128,.25)', borderRadius: '6px', overflow: 'hidden', margin: '10px 0 4px' } }, bar);
  const doneBox = h('div', { class: 'card', style: { display: 'none', borderLeft: '4px solid #22c55e', margin: '10px 0' } });
  const baseTitle = document.title;
  const body = h('div');
  const go = h('button', { class: 'btn primary' }, 'Make playlist');
  const saveBox = h('input', { type: 'checkbox' });
  const dayBox = h('input', { type: 'checkbox' });
  const stop = h('button', { class: 'btn', style: { display: 'none' } }, 'Cancel');
  stop.onclick = async () => { try { await api.aiPlaylistCancel(); } catch (e) { toast(e.message, 'error'); } };

  const keyOf = (r) => `${r.title}|${r.tracks.length}|${r.tracks[0]?.id}`;
  const dismissedKey = () => { try { return localStorage.getItem('pmp_ai_closed') || ''; } catch (e) { return ''; } };
  const close = (r) => {
    try { localStorage.setItem('pmp_ai_closed', keyOf(r)); } catch (e) {}
    body.replaceChildren(); doneBox.style.display = 'none';
  };
  const show = async (r) => {
    const tracks = r.tracks;
    let wantDay = false;
    try { wantDay = localStorage.getItem('pmp_ai_day_want') === '1'; localStorage.removeItem('pmp_ai_day_want'); } catch (e) {}
    if (wantDay) await saveDay(r);
    const days = await api.dayPlaylists().catch(() => []);
    const dayNow = days.some((d) => d.title === r.title && d.tracks.length === tracks.length && d.tracks[0]?.id === tracks[0]?.id);
    const x = h('button', { class: 'icon ic', title: 'Close this playlist', style: { marginLeft: 'auto', alignSelf: 'flex-start' }, onclick: () => close(r) }, icon('close', 30));
    body.replaceChildren(h('div', { class: 'hero' }, collage(tracks.map((t) => t.thumb)),
      h('div', null, h('div', { style: { fontWeight: 600 } }, r.title),
        h('div', { class: 'muted small' }, `${tracks.length} songs · ${r.saved ? 'saved to Plex' : 'not saved to Plex'}${dayNow ? ' · saved for today' : ''} · ${r.only ? 'only songs by or featuring ' + r.matched.join(', ') : `looked at ${r.artists_considered} artists and ${r.albums_considered ?? '?'} albums, used ${r.artists_chosen} artists · ${r.matched.length ? 'focus: ' + r.matched.join(', ') : 'no artist in your request matched the library'}`}${r.excluded?.length ? ' · left out: ' + r.excluded.join(', ') : ''}`),
        r.note ? h('div', { class: 'muted small', style: { marginTop: '4px' } }, r.note) : null,
        h('div', { class: 'row', style: { marginTop: '14px' } },
          h('button', { class: 'btn primary', onclick: () => P.playQueue(tracks, 0, r.title) }, iconLabel('play', 'Play')),
          h('button', { class: 'btn', onclick: () => P.playQueue(shuffle(tracks), 0, r.title) }, 'Shuffle'),
          r.saved ? null : h('button', { class: 'btn', onclick: async (e) => { try { await api.aiPlaylistSave(); e.target.replaceWith('Saved to Plex'); } catch (x) { toast(x.message, 'error'); } } }, 'Save to Plex'),
          dayNow ? null : h('button', { class: 'btn', onclick: async (e) => { const b = e.currentTarget; if (await saveDay(r)) b.replaceWith('Saved for today'); } }, 'Save for the day'))), x),
      trackTable(tracks.map((t) => (t.track_artist ? { ...t, artist: t.track_artist } : t)), { source: r.title, art: true }));
  };

  async function poll() {
    for (let i = 0; i < 400; i++) {
      const r = await api.aiPlaylistStatus();
      if (!r.running) {
        go.disabled = false; stop.style.display = 'none'; document.title = baseTitle;
        if (r.error) { barBox.style.display = 'none'; doneBox.style.display = 'none'; status.textContent = `Failed: ${r.error}`; return; }
        if (r.result) {
          bar.style.width = '100%'; barBox.style.display = 'none'; status.textContent = '';
          doneBox.style.display = 'block';
          doneBox.replaceChildren(h('span', { class: 'flagmark' }, icon('done', 20)), h('b', null, 'Done. '), `"${r.result.title}" is ready with ${r.result.tracks.length} songs${r.result.saved ? ' and saved to Plex' : ''}.`);
          document.title = 'Playlist ready';
          toast('Playlist ready');
          show(r.result);
        }
        return;
      }
      stop.style.display = 'inline-block'; doneBox.style.display = 'none'; barBox.style.display = 'block';
      bar.style.width = `${Math.max(5, Math.round((((r.step - 1) + (r.sub || 0)) / r.steps) * 100))}%`;
      status.textContent = `Step ${r.step} of ${r.steps}: ${r.stage}… (${r.elapsed_s}s). ${r.elapsed_s > 90 ? 'Each part is a small question, so a long wait on one part means the model is slow or stuck. Check the model server is running, or cancel.' : ''}`;
      document.title = `${Math.round((((r.step - 1) + (r.sub || 0)) / r.steps) * 100)}% · AI playlist`;
      await new Promise((res) => setTimeout(res, 1500));
    }
  }
  go.onclick = async () => {
    if (prompt.value.trim().length < 3) { toast('Say what you want first.', 'error'); return; }
    try {
      try { if (dayBox.checked) localStorage.setItem('pmp_ai_day_want', '1'); else localStorage.removeItem('pmp_ai_day_want'); } catch (e) {}
      go.disabled = true; body.replaceChildren(); doneBox.style.display = 'none'; barBox.style.display = 'block'; bar.style.width = '3%'; status.textContent = 'Starting…';
      const r = await api.aiPlaylistStart(prompt.value.trim(), Number(len.value) || 40, Number(variety.value), saveBox.checked);
      if (!r.started) toast('One is already being made. Showing it when done.');
      poll();
    } catch (e) { go.disabled = false; toast(e.message, 'error'); }
  };

  root.append(compact ? h('h3', null, 'AI playlist') : h('h2', null, 'AI playlist'),
    h('p', { class: 'muted small' }, compact ? 'Say what you want to hear, e.g. mostly Logic and Eminem plus songs like those. Tick Save to Plex to keep it as a playlist, or Save for the day to keep it on Home (here, on your phone and on the TV) until midnight.' : 'Name an artist ("my favorite Logic songs") to get only songs they made or feature on. Add "and similar", "mostly" or "plus some" to bring in other artists; say "no Nas" to leave an artist out completely. The AI picks in small steps (artists, then albums, then songs), so it can take a few minutes. Tick Save to Plex to keep it for good, or Save for the day to keep it on Home on every device until midnight.'),
    prompt, h('div', { class: 'row wrap', style: { marginTop: '8px' } }, h('span', { class: 'muted small' }, 'Songs:'), len,
      h('span', { class: 'muted small', style: { marginLeft: '12px' } }, 'Closer to what I like'), variety, h('span', { class: 'muted small' }, 'More variety'),
      h('label', { class: 'row small' }, saveBox, 'Save to Plex'), h('label', { class: 'row small', title: 'Keeps it on Home in the web, phone and TV apps until midnight' }, dayBox, 'Save for the day'), go, stop), barBox, status, doneBox, body, compact ? null : activityPanel());
  const cur = await api.aiPlaylistStatus().catch(() => null);
  if (cur?.running) { go.disabled = true; root.dataset.open = '1'; poll(); } else if (cur?.result && keyOf(cur.result) !== dismissedKey()) { root.dataset.open = '1'; show(cur.result); }
  return root;
}

export default () => aiPanel(false);
