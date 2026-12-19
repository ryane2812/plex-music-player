import { api } from '../api.js';
import { h, guard, when, fmtTime } from '../ui.js';

export default async function () {
  const [tags, arts, edits, renames, merges] = await Promise.all([api.tagLog(), api.artLog(), api.audioEdits(), api.renameLog(), api.mergeLog().catch(() => [])]);
  const root = h('div', { class: 'stack' }, h('h2', null, 'Changes and undo'));
  const section = (title, items, mk) => {
    root.append(h('h3', null, title));
    if (!items.length) root.append(h('p', { class: 'muted small' }, 'None yet.'));
    for (const it of items) root.append(mk(it));
  };
  const row = (text, sub, done, undo) => {
    const b = h('button', { class: 'btn small' }, 'Undo');
    const status = h('span', { class: 'muted small' }, done ? 'Undone' : '');
    const card = h('div', { class: 'card row' }, h('div', { class: 'grow' }, h('b', null, text), h('div', { class: 'muted small' }, sub)), done ? status : b);
    b.onclick = guard(b, async () => { await undo(); b.replaceWith(h('span', { class: 'muted small' }, 'Undone')); });
    return card;
  };
  section('Artist merges', merges, (m) => {
    const sub = `${m.folds.map((f) => f.name).join(', ')} → ${m.main} · ${m.songs || 0} song(s), ${m.tag_fixes || 0} tag fix(es)${m.trashed ? `, ${m.trashed} sent to Trash (restore from Trash)` : ''} · ${when(m.at)}${m.status === 'running' ? ' · running' : m.status === 'failed' ? ' · stopped part way' : ''}`;
    const card = row(`Merged into ${m.main}`, sub, m.undone || m.status === 'running', () => api.mergeUndo(m.id));
    const left = m.batches.map((b, i) => [b, i]).filter(([b]) => !b.undone);
    if (!m.undone && m.status !== 'running' && left.length > 1) {
      card.append(h('div', { class: 'row wrap small', style: { flexBasis: '100%', gap: '6px' } }, h('span', { class: 'muted' }, 'Or undo one batch:'),
        left.map(([b, i]) => { const x = h('button', { class: 'btn small' }, `Batch ${i + 1} (${b.songs})`); x.onclick = guard(x, async () => { await api.mergeUndo(m.id, i); x.replaceWith(h('span', { class: 'muted' }, `Batch ${i + 1} undone`)); }); return x; })));
      card.classList.add('wrap');
    }
    return card;
  });
  section('Tag edits', tags, (t) => row(`${t.files} file(s)`, when(t.at), t.undone, () => api.undoTags(t.batch_id)));
  section('Cover changes', arts, (t) => row(t.title || `${t.tracks} file(s)`, when(t.at), t.undone, () => api.undoArt(t.batch_id)));
  section('Trims', edits, (t) => row(t.title, `${fmtTime(t.old_duration)} → ${fmtTime(t.new_duration)} · ${when(t.created_at)}`, t.undone, () => api.audioUndo(t.id)));
  section('Renames', renames, (t) => row(t.name, `${t.files} file(s) · ${when(t.at)}`, t.undone, () => api.renameUndo(t.batch_id)));
  return root;
}
