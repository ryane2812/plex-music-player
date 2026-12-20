// Moods page: every mood AI search knows, how many songs carry it, and those songs. Tags are kept in Prex only.
import { api } from '../api.js';
import { h, toast, guard } from '../ui.js';
import { iconLabel } from '../icons.js';
import { trackTable } from '../components.js';
import { playAiSearch } from '../aicard.js';

const SOURCE = { plex: 'Plex genre', model: 'AI model', user: 'you' };

export default async function ({ params: [mood] }) {
  const m = mood ? decodeURIComponent(mood) : null;
  const s = await api.moods();
  const root = h('div', null, h('h2', null, m ? `Mood: ${m}` : 'Moods'));
  const job = s.job || {};
  const last = job.last ? (job.last.error ? `Last run failed: ${job.last.error}` : `Last run tagged ${job.last.tagged} of ${job.last.looked_at} songs.`) : 'Not run yet.';
  const tagBtn = h('button', { class: 'btn small' }, job.running ? 'Tagging…' : 'Tag 100 songs now');
  tagBtn.disabled = !!job.running;
  tagBtn.onclick = guard(tagBtn, async () => { const r = await api.moodsTagNow(100); toast(r.started ? 'Tagging started. Reload this page to see progress.' : 'Tagging is already running.'); });
  root.append(h('div', { class: 'card', style: { marginBottom: '12px' } },
    h('p', { class: 'small', style: { margin: '0 0 6px' } },
      `${s.tagged} songs tagged${s.library ? ` of ${s.library}` : ''}. Your AI model tags songs overnight after the Daily Mix, until 5 AM. ` +
      'Tags stay in Prex (not in your files or Plex). Correct a song from its menu: Moods (for AI search).'),
    h('div', { class: 'row', style: { gap: '10px' } }, h('span', { class: 'muted small grow' }, (job.running ? `Tagging now: ${job.done} songs looked at. ` : '') + last), tagBtn)));
  root.append(h('div', { class: 'chips', style: { marginBottom: '14px' } }, s.moods.map((x) =>
    h('a', { class: 'btn small' + (x.mood === m ? ' sel' : ''), href: `#/moods/${encodeURIComponent(x.mood)}` }, `${x.mood} (${x.songs})`))));
  if (!m) return root;
  const r = await api.moodSongs(m);
  root.append(h('div', { class: 'row', style: { gap: '8px', marginBottom: '10px' } },
    h('button', { class: 'btn primary', onclick: () => playAiSearch(m) }, iconLabel('play', `Play "${m}" as AI search`, 22)),
    h('span', { class: 'muted small' }, `${r.tracks.length} songs. Where each tag came from: ` +
      Object.entries(r.tracks.reduce((a, t) => ({ ...a, [t.mood_source]: (a[t.mood_source] || 0) + 1 }), {})).map(([k, v]) => `${SOURCE[k] || k} ${v}`).join(', '))));
  if (r.tracks.length) root.append(trackTable(r.tracks, { source: `Mood: ${m}`, art: true }));
  else root.append(h('p', { class: 'muted' }, 'No songs have this mood yet.'));
  return root;
}
