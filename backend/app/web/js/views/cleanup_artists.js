import { glyph, icon } from '../icons.js';
import { api } from '../api.js';
import { h, toast, guard } from '../ui.js';
import { go } from '../components.js';

const TABS = [['suspicious', 'Suspicious artists'], ['merge', 'Merge suggestions'], ['keep', 'Keep list']];
const SKIP_KEY = 'pmp_merge_skipped';
const skipped = () => { try { return new Set(JSON.parse(sessionStorage.getItem(SKIP_KEY) || '[]')); } catch { return new Set(); } };
const skip = (k) => { const s = skipped(); s.add(k); try { sessionStorage.setItem(SKIP_KEY, JSON.stringify([...s])); } catch { /* fine */ } };

export default async function ({ params: [tabParam] }) {
  const tab = TABS.some(([k]) => k === tabParam) ? tabParam : 'suspicious';
  const root = h('div', { class: 'stack' });
  const tabs = h('div', { class: 'tabs', style: { margin: 0 } }, TABS.map(([k, label]) =>
    h('button', { class: 'btn' + (k === tab ? ' sel' : ''), 'aria-pressed': String(k === tab), onclick: () => go(k === 'suspicious' ? '#/cleanup/artists' : `#/cleanup/artists/${k}`) }, label)));
  const body = h('div', { class: 'stack' });
  root.append(h('h2', { style: { margin: 0 } }, 'Messy artists'), tabs, body);
  if (tab === 'merge') await mergeTab(body);
  else if (tab === 'keep') await keepTab(body);
  else await suspiciousTab(body);
  return root;
}

async function suspiciousTab(body) {
  body.replaceChildren(h('p', { class: 'muted' }, 'Reading every artist can take a minute on a big library…'));
  const r = await api.suspicious();
  const list = h('div', { class: 'stack' });
  for (const a of r.artists) {
    const keepBtn = h('button', { class: 'btn small' }, 'This artist is real');
    const card = h('div', { class: 'card stack' },
      h('div', { class: 'row' }, h('b', { class: 'grow' }, a.name), h('span', { class: 'muted small' }, a.reasons.join(' · ')),
        h('a', { class: 'btn small primary', href: `#/cleanup/fix/${a.artist_id}` }, 'Fix tags'), keepBtn),
      h('div', { class: 'muted small mono' }, a.tracks.slice(0, 3).map((t) => h('div', null, t.file))));
    keepBtn.onclick = guard(keepBtn, async () => { await api.keepArtist(a.name); card.remove(); toast(`Kept "${a.name}"`); });
    list.append(card);
  }
  body.replaceChildren(h('p', { class: 'muted' }, `${r.suspicious} look odd, ${r.strong} of them strongly. Artists you keep are never flagged again. To fold one artist into another, use Merge suggestions.`), list);
}

async function keepTab(body) {
  const keep = await api.keepList().catch(() => []);
  body.replaceChildren(h('p', { class: 'muted' }, 'Artists you said are real. They are never flagged and never suggested for folding into another artist.'),
    keep.length ? h('div', { class: 'chips' }, keep.map((k) => {
      const name = k.name || k;
      const b = h('button', { class: 'btn small', title: 'Stop keeping', style: { gap: '6px' } }, name, glyph('close', 14));
      b.onclick = guard(b, async () => { await api.unkeepArtist(name); b.remove(); });
      return b;
    })) : h('p', { class: 'muted' }, 'None yet.'));
}

async function mergeTab(body) {
  body.replaceChildren(h('p', { class: 'muted' }, 'Looking for artists to merge…'));
  let data = await api.mergeSuggestions();
  let filter = 'all';
  let timer = null;
  const hidden = skipped();
  const keyOf = (s) => `${s.main.id}:${s.folds.map((f) => f.id).join(',')}`;

  const chips = [['all', 'All'], ['rule', 'Feat. / collab'], ['near', 'Near-match'], ['model', 'Model checked']];
  const ask = h('button', { class: 'btn small' });
  ask.onclick = guard(ask, async () => { await api.mergeHints(); watch(); });
  async function watch() {
    clearTimeout(timer);
    const st = await api.mergeHintsStatus().catch(() => null);
    if (st?.running && body.isConnected) { data.hints = st; draw(); timer = setTimeout(watch, 2000); return; }
    data = await api.mergeSuggestions();
    if (st?.error) toast(st.error, 'error');
    draw();
  }

  function card(s) {
    const notSame = h('button', { class: 'btn small', title: 'These are different artists. Never suggest this pair again.' }, 'Not the same');
    notSame.onclick = guard(notSame, async () => {
      for (const f of s.folds) await api.mergeDismiss(s.main.name, f.name);
      data.suggestions = data.suggestions.filter((x) => x !== s);
      const again = h('button', { class: 'btn small', style: { marginLeft: '10px' }, onclick: async () => { for (const f of s.folds) await api.mergeDismiss(s.main.name, f.name, true); data = await api.mergeSuggestions(); draw(); } }, 'Undo');
      toast(h('span', null, `"${s.folds.map((f) => f.name).join(', ')}" will not be suggested again.`, again));
      draw();
    });
    const skipBtn = h('button', { class: 'btn small', title: 'Hide for now. It comes back next time you open this page.', onclick: () => { skip(keyOf(s)); hidden.add(keyOf(s)); draw(); } }, 'Skip');
    const hint = s.hint ? h('div', { class: 'row small mergehint' + (s.hint.same ? ' same' : ' diff') }, icon('wand', 20),
      h('span', null, `Model: ${s.hint.same ? 'likely the same artist' : 'probably different artists'}${s.hint.reason ? `. ${s.hint.reason}` : ''}`)) : null;
    return h('div', { class: 'card row wrap', style: { gap: '12px 24px' } },
      h('div', { class: 'stack grow', style: { gap: '6px', minWidth: '320px' } },
        h('div', { class: 'row wrap', style: { gap: '6px 10px' } }, h('b', null, s.main.name), h('span', { class: 'muted' }, '←'), h('span', null, s.folds.map((f) => f.name).join(', '))),
        h('div', { class: 'row wrap small', style: { gap: '8px' } },
          h('span', { class: 'mergekind ' + s.kind }, s.kind === 'rule' ? 'Feat. / collab' : 'Near-match'),
          h('span', { class: 'muted' }, s.why), h('span', { class: 'muted' }, `· ${s.songs} song${s.songs === 1 ? '' : 's'} to merge`)),
        hint),
      h('div', { class: 'row wrap' },
        h('a', { class: 'btn small primary', href: `#/merge/${[s.main.id, ...s.folds.map((f) => f.id)].join(',')}` }, 'Review'), notSame, skipBtn));
  }

  function draw() {
    const all = data.suggestions.filter((s) => !hidden.has(keyOf(s)));
    const shown = all.filter((s) => filter === 'all' || (filter === 'model' ? !!s.hint : s.kind === filter));
    const st = data.hints || {};
    ask.disabled = !!st.running || !data.unchecked;
    ask.textContent = st.running ? `Asking the model… ${st.done} of ${st.total}` : data.unchecked ? `Ask the model about ${data.unchecked} unclear pair${data.unchecked === 1 ? '' : 's'}` : 'Every unclear pair has a model hint';
    body.replaceChildren(
      h('p', { class: 'muted', style: { margin: 0 } }, `${all.length} suggestion${all.length === 1 ? '' : 's'}. Review shows every song before anything changes. The model only gives hints; you decide.`),
      h('div', { class: 'row wrap' },
        h('div', { class: 'chips' }, chips.map(([k, label]) => h('button', { class: 'btn small' + (filter === k ? ' sel' : ''), 'aria-pressed': String(filter === k), onclick: () => { filter = k; draw(); } }, label))),
        h('div', { class: 'grow' }), ask),
      shown.length ? h('div', { class: 'stack' }, shown.map(card))
        : h('p', { class: 'muted' }, all.length ? 'Nothing under this filter.' : 'Nothing to merge. Skipped suggestions come back next time; "Not the same" pairs do not.'));
  }
  draw();
  if (data.hints?.running) watch();
}
