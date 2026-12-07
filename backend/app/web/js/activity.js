// "Model activity" panel: live tokens and tokens per second while the model works, and the last finished run.
import { api } from './api.js';
import { h, when } from './ui.js';

const fmt = (n) => (n == null ? '–' : Number(n).toLocaleString());
const stat = (label, value, note) => h('div', { style: { minWidth: '110px' } },
  h('div', { style: { fontSize: '22px', fontWeight: '600' } }, value),
  h('div', { class: 'muted small' }, label + (note ? ` ${note}` : '')));

export function activityPanel() {
  const body = h('div', { class: 'stack' }, h('p', { class: 'muted small' }, 'Checking…'));
  const root = h('div', { class: 'card stack' }, h('b', null, 'Model activity'), body);
  let timer = 0, failed = 0;

  const draw = (s) => {
    const parts = [];
    const L = s.live;
    if (L) {
      parts.push(h('p', { class: 'small' }, h('b', null, `${L.kind}: `), `${L.model} on ${L.server}`),
        h('p', { class: 'ok small' }, `Working: ${L.phase} · ${L.elapsed_s}s so far${L.wait_s != null && L.wait_s > 5 ? ` (${L.wait_s}s waiting for the first token)` : ''}`),
        h('div', { class: 'row wrap', style: { gap: '24px' } },
          stat('tokens out', (L.out_tokens ? '~' : '') + fmt(L.out_tokens)),
          stat('tokens per second', L.tps == null ? '–' : L.tps),
          L.think_tokens ? stat('of those thinking', '~' + fmt(L.think_tokens)) : null,
          L.prompt_tokens ? stat('prompt tokens', fmt(L.prompt_tokens)) : null,
          stat('requests', L.calls)),
        L.detail ? h('p', { class: 'muted small' }, L.detail) : null);
    } else {
      parts.push(h('p', { class: 'muted small' }, 'Idle. Numbers appear here while a mix or playlist is being made.'));
    }
    const R = s.last;
    if (R) {
      parts.push(h('hr', { style: { border: '0', borderTop: '1px solid rgba(128,128,128,.25)', width: '100%' } }),
        h('p', { class: 'small' }, h('b', null, 'Last run: '), `${R.kind}, ${when(R.finished_at)} UTC · ${R.model} on ${R.server}`),
        h('p', { class: R.ok ? 'ok small' : 'err small' },
          R.ok ? `Done in ${R.seconds}s${R.picked != null ? ` · ${R.picked} of ${R.wanted} songs picked${R.pool ? ` from ${R.pool}` : ''}` : ''}` : `Failed after ${R.seconds}s: ${R.error || 'unknown error'}`),
        h('div', { class: 'row wrap', style: { gap: '24px' } },
          stat('tokens out', fmt(R.out_tokens)),
          stat('avg tokens per second', R.tps == null ? '–' : R.tps),
          R.think_tokens ? stat('of those thinking', '~' + fmt(R.think_tokens)) : null,
          stat('prompt tokens', fmt(R.prompt_tokens), R.prompt_tokens ? '' : '(server did not say)'),
          stat('requests', R.calls)),
        R.reply ? h('details', null, h('summary', { class: 'muted small' }, 'What the model replied'), h('pre', { class: 'small', style: { whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' } }, R.reply)) : null);
    }
    body.replaceChildren(...parts);
  };

  const tick = async () => {
    if (!root.isConnected && timer) { clearInterval(timer); timer = 0; return; }
    try { draw(await api.mixActivity()); failed = 0; } catch (e) { if (++failed >= 3) body.replaceChildren(h('p', { class: 'err small' }, e.message)); }
  };
  tick();
  timer = setInterval(tick, 1000);
  return root;
}
