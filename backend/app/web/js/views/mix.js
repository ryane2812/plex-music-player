import { api } from '../api.js';
import { iconLabel } from '../icons.js';
import { h, toast, when } from '../ui.js';
import { trackTable, collage, shuffle } from '../components.js';
import * as P from '../player.js';
import { activityPanel } from '../activity.js';

export default async function () {
  const root = h('div');
  const style = h('div', { class: 'chips' });
  let sel = 'balanced';
  const status = h('p', { class: 'muted small' });
  const body = h('div');
  root.append(h('h2', null, 'Daily Mix'), body, h('h3', null, 'Make a new mix now'),
    h('p', { class: 'muted small' }, 'Familiar leans on songs you already like. Exploratory brings in more you have not heard much.'),
    style, h('div', { class: 'spacer' }), status, activityPanel());

  const drawChips = () => style.replaceChildren(...['familiar', 'balanced', 'exploratory'].map((s) =>
    h('button', { class: 'btn' + (s === sel ? ' sel' : ''), onclick: () => { sel = s; drawChips(); } }, s[0].toUpperCase() + s.slice(1))),
    h('button', { class: 'btn primary', id: 'gen', onclick: generate }, 'Generate'));

  const show = (r) => {
    const m = r.mix;
    if (!m) { body.replaceChildren(h('p', { class: 'muted' }, 'No mix yet. Generate one below, or wait for the nightly run.')); return; }
    body.replaceChildren(h('div', { class: 'hero' }, collage(m.tracks.map((t) => t.thumb)),
      h('div', null, h('div', { class: 'muted small' }, `${m.style} · ${m.length} songs · made ${when(m.created_at)}`),
        h('div', { class: 'muted small' }, m.note || ''),
        r.heard_today ? h('div', { class: 'muted small' }, `${r.heard_today} already heard today, moved to the end. Unheard songs come first.`) : null,
        h('div', { class: 'row', style: { marginTop: '14px' } },
          h('button', { class: 'btn primary', onclick: () => P.playQueue(m.tracks, 0, 'Daily Mix') }, iconLabel('play', 'Play')),
          h('button', { class: 'btn', onclick: () => P.playQueue(shuffle(m.tracks), 0, 'Daily Mix') }, 'Shuffle')))),
      trackTable(m.tracks, { source: 'Daily Mix', art: true }));
    status.textContent = r.error ? `Last problem: ${r.error}` : '';
  };

  async function generate() {
    try {
      await api.setMixSettings({ style: sel });
      await api.mixGenerate();
      toast('Generating. This can take a few minutes.');
      for (let i = 0; i < 300; i++) {
        await new Promise((r) => setTimeout(r, 4000));
        const r = await api.mixLatest();
        status.textContent = r.generating ? (r.stage ? `Working: ${r.stage}…` : 'Working…') : (r.error ? `Failed: ${r.error}` : 'Done.');
        if (!r.generating) { show(r); return; }
      }
    } catch (e) { toast(e.message, 'error'); }
  }

  const [r, s] = await Promise.all([api.mixLatest(), api.mixSettings().catch(() => null)]);
  if (s?.style) sel = s.style;
  drawChips(); show(r);
  if (r.generating) status.textContent = 'A mix is being generated…';
  return root;
}
