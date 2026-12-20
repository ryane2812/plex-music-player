// The recipe card for an AI search radio ("Logic and friends"): what Prex understood, sliders for each share, the
// three "like" presets, notes from live learning, and Save as playlist. Changes apply to the next songs added.
import { glyph, iconLabel } from './icons.js';
import { h, toast } from './ui.js';
import * as P from './player.js';

const PRESET_NAMES = { mostly_sound: 'Mostly sound', sound_only: 'Sound only', same_circle: 'Same circle' };

/** Starts an AI search from typed text and reports what happened. */
export async function playAiSearch(text) {
  toast(`AI search: reading "${text}"…`);
  try {
    const r = await P.startAiRadio(text);
    if (r.offline) toast(r.message, r.tracks?.length ? 'info' : 'error');
    else if (!r.tracks?.length) toast(r.message || 'Nothing in your library fits that request.', 'error');
    return r;
  } catch (e) { toast(`AI search failed: ${e.message}`, 'error'); return null; }
}

/** The card for the AI radio playing now, or null. `compact` drops the moods line (queue panel). */
export function aiCard({ compact = false } = {}) {
  const ai = P.state.ai;
  if (!ai?.card) return null;
  const c = ai.card;
  const root = h('div', { class: 'card aicard' });
  const save = h('button', { class: 'btn small' }, iconLabel('playlist', 'Save as playlist', 18));
  save.onclick = async () => {
    save.disabled = true;
    try { const r = await P.saveAiRadio(); toast(`Saved to Plex: ${r.title} (${r.songs} songs)`); } catch (e) { toast(e.message, 'error'); }
    save.disabled = false;
  };
  root.append(h('div', { class: 'row', style: { gap: '8px', marginBottom: '8px' } },
    glyph('wand', 20), h('b', { class: 'grow ellipsis' }, `AI search playing: "${c.label}"`), save));

  if (c.kind === 'like' || c.kind === 'artist_friends') {
    root.append(h('div', { class: 'chips', style: { marginBottom: '8px' } }, c.presets.map((p) =>
      h('button', { class: 'btn small' + (c.preset === p ? ' sel' : ''), onclick: () => P.aiChange({ preset: p }) }, PRESET_NAMES[p] || p))));
  }
  const shares = Object.fromEntries(c.shares.map((s) => [s.bucket, s.pct]));
  for (const s of c.shares) {
    const out = h('span', { class: 'small', style: { minWidth: '40px', textAlign: 'right' } }, `${s.pct}%`);
    const range = h('input', { type: 'range', min: 0, max: 100, step: 1, value: s.pct, class: 'grow', 'aria-label': `${s.label} share` });
    range.oninput = () => { out.textContent = `${range.value}%`; };
    range.onchange = () => P.aiChange({ shares: { ...shares, [s.bucket]: Number(range.value) } });
    root.append(h('div', { class: 'row aishare' },
      h('span', { class: 'small ellipsis', style: { width: '170px' } }, s.label.charAt(0).toUpperCase() + s.label.slice(1)), range, out));
  }
  const lines = [];
  if (!compact && c.moods?.length) lines.push(`Moods: ${c.moods.join(', ')}`);
  if (c.history) lines.push(`From your history: ${c.history.filter.replace('_', ' ')}${c.history.from ? ` (${c.history.from.slice(0, 4)}${c.history.to && c.history.to.slice(0, 4) !== c.history.from.slice(0, 4) ? '–' + c.history.to.slice(0, 4) : ''})` : ''}`);
  if (c.excluded?.length) lines.push(`Left out: ${c.excluded.join(', ')}`);
  if (c.unmatched?.length) lines.push(`Not found in your library: ${c.unmatched.join(', ')}`);
  for (const n of c.notes || []) lines.push(n);
  if (lines.length) root.append(h('div', { class: 'muted small', style: { marginTop: '6px' } }, lines.map((l) => h('div', null, l))));
  root.append(h('div', { class: 'muted small', style: { marginTop: '4px' } }, 'Changes apply to the next songs added.'));
  return root;
}
