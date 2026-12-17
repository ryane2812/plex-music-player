// Duplicates on one artist, shown inside the artist page. Every song you have more than once, and every album checked
// against its YouTube Music tracklist: more songs than YouTube Music lists, songs not on the tracklist, and track
// numbers that differ. Prex only suggests; nothing is trashed or rewritten until you press a button.
import { api } from '../api.js';
import { icon, iconLabel } from '../icons.js';
import { h, toast, guard, confirmDialog, backupBox, fmtTime, when } from '../ui.js';
import { artImg } from '../components.js';
import * as P from '../player.js';

const quality = (t) => [t.codec ? t.codec.toUpperCase() : '', t.bitrate ? `${t.bitrate} kbps` : ''].filter(Boolean).join(' ');
const mark = (t) => (t.explicit === 1 ? h('span', { class: 'flagmark', title: 'Explicit' }, icon('explicit', 16)) : t.explicit === 0 ? h('span', { class: 'small muted' }, 'clean') : null);

export function dupesView({ id, name, onExit }) {
  const root = h('div', { class: 'stack cmp' });
  const head = h('div', { class: 'card cmp-head' });
  const body = h('div', { class: 'stack' });
  root.append(head, body);
  let data = null, onlyProblems = true, startedAt = 0, timer = null;
  const picks = new Map();          // album id -> edition browse id
  const gone = new Set();           // songs trashed from this page
  const keeps = new Map();          // group key -> track ids ticked Keep (starts with Prex's suggestion)
  const shown = [];                 // groups on screen, for Trash all unticked
  const bulk = h('button', { class: 'btn small delete' });
  const toTrash = () => shown.flatMap(({ key, copies }) => {
    const k = keeps.get(key);
    return k && k.size ? copies.filter((c) => !k.has(c.track_id)).map((c) => c.track_id) : [];
  });
  const paintBulk = () => {
    const ids = toTrash(), skip = shown.filter(({ key }) => !keeps.get(key)?.size).length;
    bulk.disabled = !ids.length;
    bulk.textContent = ids.length ? `Trash all unticked (${ids.length})` : 'Trash all unticked';
    bulk.title = `Every group: keeps the ticked copies and trashes the rest.${skip ? ` ${skip} group${skip === 1 ? ' has' : 's have'} nothing ticked and ${skip === 1 ? 'is' : 'are'} left alone.` : ''}`;
  };
  bulk.onclick = guard(bulk, async () => {
    const ids = toTrash();
    const groups = shown.filter(({ key, copies }) => keeps.get(key)?.size && copies.some((c) => !keeps.get(key).has(c.track_id))).length;
    await trash(ids, `${ids.length} unticked cop${ids.length === 1 ? 'y' : 'ies'} across ${groups} song${groups === 1 ? '' : 's'}`);
  });

  const listen = (tracks, i) => P.playQueue(tracks, i, `${name}: duplicates`, { noLog: true });   // checking copies is not a skip

  async function load() {
    clearTimeout(timer);
    const pick = [...picks].map(([a, b]) => `${a}:${b}`).join(',');
    try { data = await api.compareDupes(id, pick); } catch (e) { toast(e.message, 'error'); return; }
    draw();
    if ((data.state?.running || Date.now() - startedAt < 5000) && root.isConnected) timer = setTimeout(load, 2000);
  }
  const checkYtm = async () => {
    try { await api.compareCheck(id, name); startedAt = Date.now(); load(); } catch (e) { toast(e.message, 'error'); }
  };
  async function trash(ids, what) {
    if (!(await confirmDialog('Move to the trash?', `${what}: moved to the cleanup trash. You can restore from Library cleanup > Trash.`, 'Move to trash'))) return false;
    const r = await api.deleteFiles(ids);
    r.errors?.forEach((e) => toast(`Could not trash a song: ${e.error}`, 'error'));
    ids.filter((x) => !r.errors?.some((e) => e.track_id === x)).forEach((x) => gone.add(x));
    if (r.moved) toast(`Moved ${r.moved} song${r.moved === 1 ? '' : 's'} to the trash.`);
    draw();
    return true;
  }

  function drawHead(dupes, bad) {
    const st = data.state;
    head.replaceChildren(
      h('div', { class: 'row wrap', style: { gap: '14px 24px' } },
        h('div', { class: 'stack', style: { gap: '2px' } },
          h('b', null, 'Duplicates'),
          h('span', { class: 'muted small' }, `${dupes.length} song${dupes.length === 1 ? '' : 's'} you have more than once · ${bad} album${bad === 1 ? '' : 's'} that ${bad === 1 ? 'does' : 'do'} not match YouTube Music`)),
        h('div', { class: 'chips' },
          h('button', { class: 'btn small' + (onlyProblems ? ' sel' : ''), 'aria-pressed': String(onlyProblems), onclick: () => { onlyProblems = true; draw(); } }, 'Problems only'),
          h('button', { class: 'btn small' + (!onlyProblems ? ' sel' : ''), 'aria-pressed': String(!onlyProblems), onclick: () => { onlyProblems = false; draw(); } }, 'All albums')),
        h('div', { class: 'grow' }),
        h('span', { class: 'muted small', title: when(data.checked_at) }, data.checked_at ? `YouTube Music checked ${when(data.checked_at)}` : 'Not checked against YouTube Music yet'),
        h('button', { class: 'btn small', disabled: !!st?.running, onclick: checkYtm }, data.checked_at ? 'Check again' : 'Check YouTube Music'),
        h('button', { class: 'btn small', onclick: onExit }, 'Back to library view')),
      st?.running ? h('div', { class: 'stack', style: { gap: '6px' } },
        h('span', { class: 'muted small' }, `${st.step}… ${st.total ? `${st.done} of ${st.total}` : ''}`),
        h('div', { class: 'bar' }, h('div', { style: { width: st.total ? `${Math.round((st.done / st.total) * 100)}%` : '8%' } }))) : null,
      st?.error && !st.running ? h('p', { class: 'err small', style: { margin: 0 } }, `Problem: ${st.error}`) : null,
      data.files_known ? null : h('p', { class: 'muted small', style: { margin: 0 } }, 'Run Library cleanup > Checks once to see each copy\'s quality here.'));
  }

  async function notDupes(ids, title, undo = false) {
    await api.compareNotDupes(ids, undo);
    if (!undo) {
      const again = h('button', { class: 'btn small', style: { marginLeft: '10px' }, onclick: () => notDupes(ids, title, true) }, 'Undo');
      toast(h('span', null, `"${title}": marked as different songs and hidden.`, again));
    }
    load();
  }

  function dupeCard(d) {
    const copies = d.copies.filter((c) => !gone.has(c.track_id));
    if (copies.length < 2) return null;
    // keep one or more copies; the ones left unticked are trashed when you press the button
    if (!keeps.has(d.key)) keeps.set(d.key, new Set(d.copies.some((c) => c.track_id === d.keep) ? [d.keep] : []));
    const keep = keeps.get(d.key);
    for (const x of [...keep]) if (gone.has(x)) keep.delete(x);
    shown.push({ key: d.key, copies });
    const go = h('button', { class: 'btn small primary' });
    const paint = () => {
      const n = copies.length - keep.size;
      go.disabled = !keep.size || !n;
      go.textContent = !keep.size ? 'Tick the copies to keep' : !n ? 'Keeping every copy' : `Keep ${keep.size}, trash ${n}`;
      paintBulk();
    };
    go.onclick = guard(go, async () => {
      const others = copies.filter((c) => !keep.has(c.track_id)).map((c) => c.track_id);
      await trash(others, `${others.length} cop${others.length === 1 ? 'y' : 'ies'} of "${d.title}"`);
    });
    paint();
    const rows = copies.map((c, i) => {
      const row = h('div', { class: 'duprow' + (keep.has(c.track_id) ? ' keep' : '') });
      const box = h('input', { type: 'checkbox', checked: keep.has(c.track_id), 'aria-label': `Keep the copy on ${c.album}`,
        onchange: (e) => { if (e.target.checked) keep.add(c.track_id); else keep.delete(c.track_id); row.classList.toggle('keep', e.target.checked); paint(); } });
      const trashOne = h('button', { class: 'icon ic', title: 'Move this copy to the trash', 'aria-label': `Move the copy on ${c.album} to the trash` }, icon('trash', 26, false, true));
      trashOne.onclick = guard(trashOne, () => trash([c.track_id], `This copy of "${c.title}" (${c.album})`));
      row.append(
        h('label', { class: 'row', style: { gap: '6px' } }, box, h('span', { class: 'small' }, 'Keep')),
        h('button', { class: 'icon ic', title: 'Listen (not counted as a play or skip)', 'aria-label': `Listen to the copy on ${c.album}`, onclick: () => listen(copies, i) }, icon('play', 26)),
        h('div', { class: 'dupinfo grow' },
          h('div', { class: 'ellipsis' }, mark(c), ' ', c.title),
          h('div', { class: 'small muted ellipsis' }, h('a', { href: `#/album/${c.album_id}` }, c.album), ` · ${c.kind}${c.number ? ` · track ${c.number}` : ''} · ${fmtTime(c.duration_s)}${quality(c) ? ` · ${quality(c)}` : ''}`)),
        trashOne);
      return row;
    });
    const all = h('button', { class: 'btn small delete', title: 'Move every copy of this song to the cleanup trash' }, `Trash all ${copies.length} copies`);
    all.onclick = guard(all, () => trash(copies.map((c) => c.track_id), `Every copy of "${d.title}" (${copies.length})`));
    const diff = h('button', { class: 'btn small', title: 'These are different songs that share a title. Hides this group; a new copy brings it back.' }, 'Not duplicates');
    diff.onclick = guard(diff, () => notDupes(copies.map((c) => c.track_id), d.title));
    return h('div', { class: 'card dupgroup' },
      h('div', { class: 'row wrap duphead' }, h('b', { class: 'grow' }, d.title),
        d.same_album ? h('span', { class: 'small differs' }, 'Twice in one album') : null,
        d.lengths_differ ? h('span', { class: 'small differs', title: 'More than 10 seconds apart' }, 'Lengths differ: may be different versions') : null,
        d.keep ? h('span', { class: 'small muted' }, 'Suggested copy is ticked') : h('span', { class: 'small muted' }, 'No clear best copy: you pick'),
        h('button', { class: 'btn small', onclick: () => listen(copies, 0) }, iconLabel('play', 'Play all copies', 18)), diff, all, go),
      rows);
  }

  function albumCard(a) {
    const extra = a.extra.filter((t) => !gone.has(t.track_id));
    const changes = a.renumber.map((r) => ({ ...r, on: true }));
    const yt = a.yt;
    const parts = [];
    if (!yt) parts.push(h('p', { class: 'muted small' }, data.checked_at ? 'Not found on YouTube Music, so only the duplicates above are checked.' : 'Check YouTube Music to compare this album with its tracklist.'));
    if (yt && a.too_many) parts.push(h('p', { class: 'small' }, h('b', { class: 'differs' }, 'More songs than YouTube Music lists. '), `You have ${a.count}, YouTube Music has ${yt.total}.${a.repeats ? ` ${a.repeats} of yours ${a.repeats === 1 ? 'is a repeat' : 'are repeats'} (see the songs above).` : ''}`));
    else if (a.repeats) parts.push(h('p', { class: 'small' }, `${a.repeats} song${a.repeats === 1 ? ' appears' : 's appear'} twice in this album (see the songs above).`));
    if (extra.length) {
      parts.push(h('b', { class: 'small' }, `Not on the YouTube Music tracklist (${extra.length})`),
        h('div', { class: 'stack', style: { gap: '4px' } }, extra.map((t, i) => {
          const del = h('button', { class: 'icon ic', title: 'Move to the trash', 'aria-label': `Move ${t.title} to the trash` }, icon('trash', 26, false, true));
          del.onclick = guard(del, () => trash([t.track_id], `"${t.title}"`));
          return h('div', { class: 'duprow' }, h('button', { class: 'icon ic', 'aria-label': `Listen to ${t.title}`, title: 'Listen', onclick: () => listen(extra, i) }, icon('play', 26)),
            h('div', { class: 'dupinfo grow' }, h('div', { class: 'ellipsis' }, mark(t), ' ', t.title), h('div', { class: 'small muted' }, `${t.number ? `track ${t.number} · ` : ''}${fmtTime(t.duration_s)}${quality(t) ? ` · ${quality(t)}` : ''}`)), del);
        })),
        h('p', { class: 'muted small', style: { margin: 0 } }, 'Often a bonus track from another edition, a song filed under the wrong album, or a copy with a different title. Try another edition above, or edit or trash it.'));
    }
    if (changes.length) {
      const box = backupBox();
      const fix = h('button', { class: 'btn small primary' });
      const count = () => { const n = changes.filter((c) => c.on).length; fix.disabled = !n; fix.textContent = `Write ${n} track number${n === 1 ? '' : 's'}`; };
      fix.onclick = guard(fix, async () => {
        if (!box.checked) { toast('Tick that your music folder is backed up first.', 'error'); return; }
        const r = await api.applyTags(changes.filter((c) => c.on).map((c) => ({ track_id: c.track_id, tracknumber: c.to })), true);
        toast(`Wrote ${r.written} track number${r.written === 1 ? '' : 's'}. Undo is in Library cleanup > Changes and undo. Plex is rescanning.`);
        r.errors?.forEach((e) => toast(e.error, 'error'));
        fix.disabled = true;
      });
      count();
      parts.push(h('b', { class: 'small' }, `Track numbers that differ from YouTube Music (${changes.length})`),
        h('div', { class: 'stack', style: { gap: '2px' } }, changes.map((c) => h('label', { class: 'row small', style: { gap: '10px' } },
          h('input', { type: 'checkbox', checked: true, onchange: (e) => { c.on = e.target.checked; count(); } }),
          h('span', { class: 'grow ellipsis' }, c.title), h('span', { class: 'muted' }, `${c.from} → ${c.to}`)))),
        h('div', { class: 'row wrap' }, h('label', { class: 'row small' }, box, 'My music folder is backed up'), fix));
    }
    if (yt && a.missing) parts.push(h('p', { class: 'muted small', style: { margin: 0 } }, `YouTube Music has ${a.missing} song${a.missing === 1 ? '' : 's'} on this edition that you do not. Compare to YouTube Music can get ${a.missing === 1 ? 'it' : 'them'}.`));
    if (yt && a.ok && !a.missing) parts.push(h('p', { class: 'ok small', style: { margin: 0 } }, 'Matches YouTube Music.'));
    const ed = yt && yt.editions.length > 1 ? h('label', { class: 'row small muted', style: { gap: '6px' } }, 'Compare with',
      h('select', { style: { width: 'auto', maxWidth: '100%' }, onchange: (e) => { picks.set(a.album_id, e.target.value); load(); } },
        yt.editions.map((x) => h('option', { value: x.browse_id, selected: x.browse_id === yt.browse_id }, `${x.title} · ${x.total} songs`)))) : null;
    return h('div', { class: 'card stack' },
      h('div', { class: 'row', style: { gap: '14px', alignItems: 'flex-start' } },
        h('a', { href: `#/album/${a.album_id}`, style: { flex: 'none' } }, artImg(a.thumb, 120, 'art', 64)),
        h('div', { class: 'stack grow', style: { gap: '2px' } },
          h('a', { href: `#/album/${a.album_id}` }, h('b', null, a.title)),
          h('span', { class: 'small muted' }, [a.year, a.kind, `${a.count} song${a.count === 1 ? '' : 's'} in your library`, yt ? `${yt.total} on YouTube Music` : ''].filter(Boolean).join(' · ')),
          yt ? h('a', { class: 'small', href: `#/ytm/album/${encodeURIComponent(yt.browse_id)}` }, 'Open on YouTube Music') : null)),
      ed, parts);
  }

  function draw() {
    if (!data) { head.replaceChildren(h('p', { class: 'muted' }, 'Loading…')); return; }
    shown.length = 0;
    const dupes = data.dupes.map(dupeCard).filter(Boolean);
    paintBulk();
    const albums = data.albums.filter((a) => !onlyProblems || !a.ok || (a.yt && a.missing));
    const bad = data.albums.filter((a) => !a.ok).length;
    drawHead(dupes, bad);
    body.replaceChildren(
      h('div', { class: 'row wrap', style: { margin: '24px 0 10px' } }, h('h3', { style: { margin: 0 } }, `Songs you have more than once (${dupes.length})`),
        h('div', { class: 'grow' }), dupes.length ? bulk : null),
      dupes.length ? h('div', { class: 'stack' }, dupes) : h('p', { class: 'muted' }, 'None.'),
      h('h3', null, `Albums checked against YouTube Music (${albums.length}${onlyProblems ? ' with something to look at' : ''})`),
      albums.length ? h('div', { class: 'dupe-albums' }, albums.map(albumCard)) : h('p', { class: 'muted' }, 'Every album matches.'));
  }

  draw();
  load();
  return root;
}
