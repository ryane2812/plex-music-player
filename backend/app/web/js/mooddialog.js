// A song's moods (used by AI search): shows each tag and where it came from, and lets you correct them.
// Your correction is kept for good; the overnight tagging never changes that song again.
import { api } from './api.js';
import { h, toast } from './ui.js';

const SOURCE = { plex: 'from Plex genres', model: 'by your AI model', user: 'set by you' };

export async function moodDialog(t) {
  let info, all;
  try { [info, all] = await Promise.all([api.trackMoods(t.id), api.moods()]); } catch (e) { toast(e.message, 'error'); return; }
  const chosen = new Set(info.moods.map((m) => m.mood));
  let energy = info.energy || '';
  const src = Object.fromEntries(info.moods.map((m) => [m.mood, m.source]));
  const chips = h('div', { class: 'chips' });
  const paint = () => chips.replaceChildren(...all.all.map((m) => h('button', {
    class: 'btn small' + (chosen.has(m) ? ' sel' : ''), title: src[m] ? SOURCE[src[m]] : 'Not tagged',
    onclick: () => { if (chosen.has(m)) chosen.delete(m); else if (chosen.size < 3) chosen.add(m); else toast('Up to 3 moods per song'); paint(); },
  }, m)));
  paint();
  const en = h('div', { class: 'chips' });
  const paintE = () => en.replaceChildren(...['', ...all.energy].map((e) => h('button', { class: 'btn small' + (energy === e ? ' sel' : ''), onclick: () => { energy = e; paintE(); } }, e || 'not set')));
  paintE();
  const now = info.moods.length
    ? info.moods.map((m) => `${m.mood} (${SOURCE[m.source] || m.source})`).join(', ')
    : (info.tagged ? 'Tagged, no moods matched.' : 'Not tagged yet. Tagging runs overnight after the Daily Mix.');
  const done = () => bg.remove();
  const bg = h('div', { class: 'dialog-bg', onclick: (e) => { if (e.target === bg) done(); } },
    h('div', { class: 'dialog', style: { maxWidth: '560px' } },
      h('h3', null, `Moods: ${t.title}`), h('p', { class: 'muted small' }, `Now: ${now}`),
      h('p', { class: 'small' }, 'Pick up to 3 moods:'), chips,
      h('p', { class: 'small' }, 'Energy:'), en,
      h('div', { class: 'row', style: { justifyContent: 'flex-end', marginTop: '12px' } },
        h('button', { class: 'btn', onclick: done }, 'Cancel'),
        h('button', { class: 'btn primary', onclick: async () => {
          try { await api.setTrackMoods(t.id, [...chosen], energy || null); toast('Moods saved'); done(); } catch (e) { toast(e.message, 'error'); }
        } }, 'Save'))));
  document.body.append(bg);
}
