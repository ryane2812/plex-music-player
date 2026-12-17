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
    if (!(await confirmDialog('Move to the trash?', `${what} goes to the cleanup trash. You can restore it from Library cleanup > Trash.`, 'Move to trash'))) return false;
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

  function dupeCard(d) {
    const copies = d.copies.filter((c) => !gone.has(c.track_id));
    if (copies.length < 2) return null;
    let keep = copies.some((c) => c.track_id === d.keep) ? d.keep : null;
    const go = h('button', { class: 'btn small primary' });
    const paint = () => { go.disabled = !keep; go.textContent = keep ? `Keep the chosen copy, trash ${copies.length - 1}` : 'Pick a copy to keep'; };
    go.onclick = guard(go, async () => {
      const others = copies.filter((c) => c.track_id !== keep).map((c) => c.track_id);
      await trash(others, `${others.length} cop${others.length === 1 ? 'y' : 'ies'} of "${d.title}"`);
    });
    paint();
    const rows = copies.map((c, i) => {
      const radio = h('input', { type: 'radio', name: `keep-${d.key}`, checked: c.track_id === keep, 'aria-label': `Keep the copy on ${c.album}`, onchange: () => { keep = c.track_id; paint(); } });
      const trashOne = h('button', { class: 'icon ic', title: 'Move this copy to the trash', 'aria-label': `Move the copy on ${c.album} to the trash` }, icon('trash', 26, false, true));
      trashOne.onclick = guard(trashOne, () => trash([c.track_id], `This copy of "${c.title}" (${c.album})`));
      return h('div', { class: 'duprow' + (c.track_id === keep ? ' keep' : '') },
        h('label', { class: 'row', style: { gap: '6px' } }, radio, h('span', { class: 'small' }, 'Keep')),
        h('button', { class: 'icon ic', title: 'Listen (not counted as a play or skip)', 'aria-label': `Listen to the copy on ${c.album}`, onclick: () => listen(copies, i) }, icon('play', 26)),
        h('div', { class: 'dupinfo grow' },
          h('div', { class: 'ellipsis' }, mark(c), ' ', c.title),
          h('div', { class: 'small muted ellipsis' }, h('a', { href: `#/album/${c.album_id}` }, c.album), ` · ${c.kind}${c.number ? ` · track ${c.number}` : ''} · ${fmtTime(c.duration_s)}${quality(c) ? ` · ${quality(c)}` : ''}`)),
        trashOne);
    });
    return h('div', { class: 'card dupgroup' },
      h('div', { class: 'row wrap duphead' }, h('b', { class: 'grow' }, d.title),
        d.same_album ? h('span', { class: 'small differs' }, 'Twice in one album') : null,
        d.lengths_differ ? h('span', { class: 'small differs', title: 'More than 10 seconds apart' }, 'Lengths differ: may be different versions') : null,
        d.keep ? h('span', { class: 'small muted' }, 'Suggested copy is ticked') : h('span', { class: 'small muted' }, 'No clear best copy: you pick'),
        h('button', { class: 'btn small', onclick: () => listen(copies, 0) }, iconLabel('play', 'Play all copies', 18)), go),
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
    const dupes = data.dupes.map(dupeCard).filter(Boolean);
    const albums = data.albums.filter((a) => !onlyProblems || !a.ok || (a.yt && a.missing));
    const bad = data.albums.filter((a) => !a.ok).length;
    drawHead(dupes, bad);
    body.replaceChildren(
      h('h3', null, `Songs you have more than once (${dupes.length})`),
      dupes.length ? h('div', { class: 'stack' }, dupes) : h('p', { class: 'muted' }, 'None.'),
      h('h3', null, `Albums checked against YouTube Music (${albums.length}${onlyProblems ? ' with something to look at' : ''})`),
      albums.length ? h('div', { class: 'dupe-albums' }, albums.map(albumCard)) : h('p', { class: 'muted' }, 'Every album matches.'));
  }

  draw();
  load();
  return root;
}
