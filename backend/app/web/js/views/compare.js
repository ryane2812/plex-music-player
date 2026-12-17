// Compare to YouTube Music, shown inside the artist page: every release the artist has on YouTube Music next to
// what is in your library, each marked Owned, Partial (N of M), Not owned or Library only. Anything not fully owned
// opens a track list with the missing songs ticked; nothing downloads until you press the button.
import { api } from '../api.js';
import { icon, iconLabel } from '../icons.js';
import { h, toast, guard, when } from '../ui.js';
import { artImg, go } from '../components.js';
import { listen } from '../ytmplayer.js';

const LABEL = { owned: 'Owned', missing: 'Not owned', lib: 'Library only' };
const FILTERS = [['all', 'All'], ['missing', 'Not owned'], ['partial', 'Partial'], ['owned', 'Owned'], ['lib', 'Library only']];

const ago = (iso) => {
  if (!iso) return '';
  const d = (Date.now() - new Date(iso).getTime()) / 86400000;
  if (d < 1 / 24) return 'just now';
  if (d < 1) return `${Math.round(d * 24)} hours ago`;
  return d < 1.5 ? 'yesterday' : `${Math.round(d)} days ago`;
};

export function compareView({ id, name, rules, onExit }) {
  const root = h('div', { class: 'stack cmp' });
  let filter = 'all', data = null, polling = false;
  const editionPick = new Map();     // group key -> chosen edition index
  const queued = new Map();          // group key -> job id
  const kind = (title, n, type) => {   // the artist page's Albums / EPs / Singles rule
    if (type === 'EP' || (rules.ep_title && /\bEP\b/.test(title))) return 'EPs';
    if (n == null || n > rules.ep_max) return 'Albums';
    return n > rules.single_max ? 'EPs' : 'Singles';
  };

  const head = h('div', { class: 'card cmp-head' });
  const body = h('div', { class: 'stack' });
  root.append(head, body);

  let startedAt = 0;   // the check starts in a background thread, so keep asking for a few seconds even before it shows
  const check = async (browseId) => {
    try { await api.compareCheck(id, name, browseId); startedAt = Date.now(); poll(); } catch (e) { toast(e.message, 'error'); }
  };

  function chosen(g) {
    const i = Math.min(editionPick.get(g.key) || 0, Math.max(0, g.editions.length - 1));
    return g.editions[i];
  }
  function statusOf(g) {
    if (g.status === 'lib') return { status: 'lib', have: g.have, total: g.total };
    const e = chosen(g);
    const s = e.have >= e.total ? 'owned' : e.have ? 'partial' : 'missing';
    return { status: s, have: e.have, total: e.total };
  }

  function drawHead() {
    const st = data?.state;
    const counts = { all: 0, missing: 0, partial: 0, owned: 0, lib: 0 };
    for (const g of data?.groups || []) { counts.all++; counts[statusOf(g).status]++; }
    const onYtm = counts.all - counts.lib;
    const checking = st?.running ? h('div', { class: 'stack', style: { gap: '6px' } },
      h('span', { class: 'muted small' }, `${st.step}… ${st.total ? `${st.done} of ${st.total}` : ''}`),
      h('div', { class: 'bar' }, h('div', { style: { width: st.total ? `${Math.round((st.done / st.total) * 100)}%` : '8%' } }))) : null;
    head.replaceChildren(
      h('div', { class: 'row wrap', style: { gap: '14px 24px' } },
        h('div', { class: 'stack', style: { gap: '2px' } },
          h('b', null, 'Compared with YouTube Music'),
          h('span', { class: 'muted small' }, data?.checked_at
            ? `${onYtm} releases on YouTube Music · ${counts.owned} owned · ${counts.partial} partial · ${counts.missing} not owned · ${counts.lib} only in your library`
            : 'Not checked yet')),
        data?.checked_at ? h('div', { class: 'chips' }, FILTERS.map(([k, l]) =>
          h('button', { class: 'btn small' + (filter === k ? ' sel' : ''), 'aria-pressed': String(filter === k), onclick: () => { filter = k; drawHead(); drawBody(); } }, `${l} ${counts[k]}`))) : null,
        h('div', { class: 'grow' }),
        h('span', { class: 'muted small', title: when(data?.checked_at) }, data?.checked_at ? `Checked ${ago(data.checked_at)}` : ''),
        h('button', { class: 'btn small', disabled: !!st?.running, onclick: () => check() }, 'Check again'),
        h('button', { class: 'btn small', onclick: onExit }, 'Back to library view')),
      checking,
      st?.error && !st.running ? h('p', { class: 'err small', style: { margin: 0 } }, `Problem: ${st.error}`) : null,
      data?.failed ? h('p', { class: 'muted small', style: { margin: 0 } }, `${data.failed} release${data.failed === 1 ? '' : 's'} could not be read.`) : null);
    if (st?.error && /could not find/.test(st.error) && !st.running) head.append(pickArtist());
  }

  function pickArtist() {
    const box = h('div', { class: 'stack' });
    const q = h('input', { type: 'search', value: name, 'aria-label': 'Search YouTube Music for the artist' });
    const list = h('div', { class: 'ygrid' });
    const btn = h('button', { class: 'btn' }, 'Search');
    btn.onclick = guard(btn, async () => {
      const r = await api.compareSearch(q.value);
      list.replaceChildren(...(r.length ? r.map((a) => h('button', { class: 'btn', style: { justifyContent: 'flex-start', gap: '10px' }, onclick: () => check(a.browse_id) },
        a.thumb ? h('img', { src: a.thumb, alt: '', style: { width: '36px', height: '36px', borderRadius: '50%' } }) : null, a.name)) : [h('span', { class: 'muted' }, 'No artists found.')]));
    });
    box.append(h('span', { class: 'small' }, 'Pick the right artist on YouTube Music. Prex remembers it for next time.'), h('div', { class: 'row' }, q, btn), list);
    return box;
  }

  function cover(g) {
    const s = statusOf(g);
    const badge = h('span', { class: `cmp-badge ${s.status}` }, s.status === 'partial' ? `${s.have} of ${s.total}` : LABEL[s.status]);
    const ytThumb = chosen(g)?.thumb || g.thumb;
    const img = g.library_album?.thumb ? artImg(g.library_album.thumb, 300) : ytThumb ? h('img', { class: 'art', src: ytThumb, alt: '', loading: 'lazy' }) : h('div', { class: 'art' });
    return h('div', { class: `cmp-cover ${s.status}`, onclick: () => (g.library_album && s.status !== 'missing' ? go(`#/album/${g.library_album.id}`) : s.status !== 'owned' && s.status !== 'lib' && openPanel(g)) }, img, badge);
  }

  function tileFor(g) {
    const s = statusOf(g);
    const e = chosen(g);
    const job = queued.get(g.key);
    const sub = [g.year || '', g.section === 'features' && e ? e.album_artist : '', g.editions.length > 1 ? `${g.editions.length} editions` : ''].filter(Boolean).join(' · ');
    const pick = g.editions.length > 1 ? h('label', { class: 'row small muted', style: { gap: '6px' } }, 'Edition',
      h('select', { class: 'grow', style: { padding: '4px 8px' }, onchange: (ev) => { editionPick.set(g.key, Number(ev.target.value)); drawHead(); drawBody(); } },
        g.editions.map((x, i) => h('option', { value: String(i), selected: i === (editionPick.get(g.key) || 0) }, `${x.title} · ${x.total} songs${x.explicit ? '' : ' (not marked explicit)'}`)))) : null;
    let action;
    if (job) action = h('span', { class: 'small muted' }, job.text);
    else if (s.status === 'partial') action = h('button', { class: 'btn small cmp-get', onclick: () => openPanel(g) }, iconLabel('download', `Get ${s.total - s.have} missing`, 18));
    else if (s.status === 'missing') action = h('button', { class: 'btn small primary', onclick: () => openPanel(g) }, `Download · ${s.total} song${s.total === 1 ? '' : 's'}`);
    else if (s.status === 'owned') action = h('span', { class: 'small muted il' }, icon('done', 18), s.total === 1 ? 'In your library' : `All ${s.total} songs`);
    else action = h('span', { class: 'small muted' }, 'Not on YouTube Music');
    return h('div', { class: 'cmp-tile' }, cover(g), h('div', { class: 't ellipsis', title: g.title }, g.title), sub ? h('div', { class: 's ellipsis' }, sub) : null, pick,
      s.status === 'partial' ? h('div', { class: 'bar cmp-part' }, h('div', { style: { width: `${Math.round((s.have / s.total) * 100)}%` } })) : null, action);
  }

  function drawBody() {
    if (!data) { body.replaceChildren(h('p', { class: 'muted' }, 'Loading…')); return; }
    if (!data.connected) {
      body.replaceChildren(h('p', { class: 'muted' }, 'Connect YouTube Music first (Discover > Connect).'));
      return;
    }
    if (!data.checked_at) { body.replaceChildren(); return; }
    const groups = data.groups.filter((g) => filter === 'all' || statusOf(g).status === filter);
    const sections = { Albums: [], EPs: [], Singles: [], Features: [] };
    for (const g of groups) {
      if (g.section === 'features') { sections.Features.push(g); continue; }
      const e = chosen(g);
      sections[kind(g.title, e ? e.album_count || e.total : g.total, e?.type)].push(g);
    }
    const byYear = (a, b) => (Number(a.year) || 9999) - (Number(b.year) || 9999) || String(a.title).localeCompare(String(b.title));
    const out = [];
    for (const [label, list] of Object.entries(sections)) {
      if (!list.length) continue;
      out.push(h('h3', null, `${label} (${list.length})`));
      if (label === 'Features') out.push(h('p', { class: 'muted small', style: { margin: '-4px 0 6px' } }, 'Songs this artist is a guest on, from other artists\' releases. Only those songs count and download.'));
      out.push(h('div', { class: 'cmp-grid' }, list.sort(byYear).map(tileFor)));
    }
    body.replaceChildren(...(out.length ? out : [h('p', { class: 'muted' }, 'Nothing here with this filter.')]));
  }

  function openPanel(g) {
    const e = chosen(g);
    const off = new Set();
    const cta = h('button', { class: 'btn primary' });
    const count = () => {
      const n = e.tracks.filter((t) => !t.owned && !off.has(t.video_id)).length;
      cta.disabled = !n; cta.textContent = n ? `Download ${n} song${n === 1 ? '' : 's'}` : 'Nothing ticked';
    };
    // listening does not save or log anything; it plays in the YouTube Music bar above the player
    const queue = e.tracks.map((t) => ({ video_id: t.video_id, title: t.title, artist: t.artist, thumb: t.thumb || e.thumb }));
    const artistId = g.section === 'features' ? e.artist_id : (data.browse_id || e.artist_id);
    const artistName = g.section === 'features' ? e.album_artist : name;
    const link = (hash, text, label) => h('a', { href: hash, title: label, onclick: () => bg.remove() }, text);
    const rows = e.tracks.map((t, i) => {
      const tag = h('span', { class: 'small' });
      const paint = () => { tag.textContent = t.owned ? 'In library' : off.has(t.video_id) ? 'Skipped' : 'Will download'; tag.className = 'small ' + (t.owned ? 'ok' : off.has(t.video_id) ? 'muted' : 'cmp-will'); };
      paint();
      const cb = h('input', { type: 'checkbox', checked: !t.owned, disabled: t.owned, onchange: (ev) => { if (ev.target.checked) off.delete(t.video_id); else off.add(t.video_id); paint(); count(); } });
      const play = h('button', { class: 'icon ic', title: `Listen to ${t.title}`, 'aria-label': `Listen to ${t.title}`,
        onclick: (ev) => { ev.preventDefault(); ev.stopPropagation(); listen(queue, i); } }, icon('play', 26));
      return h('label', { class: 'cmp-row' + (t.owned ? ' owned' : '') }, cb, h('span', { class: 'muted', style: { width: '22px', textAlign: 'right' } }, t.number || i + 1),
        play, t.explicit ? h('span', { class: 'flagmark', title: 'Explicit' }, icon('explicit', 16)) : null, h('span', { class: 'grow ellipsis' }, t.title), tag);
    });
    const bg = h('div', { class: 'dialog-bg', onclick: (ev) => { if (ev.target === bg) bg.remove(); } });
    cta.onclick = guard(cta, async () => {
      const ids = e.tracks.filter((t) => !t.owned && !off.has(t.video_id)).map((t) => t.video_id);
      const r = await api.compareDownload(id, g.key, e.browse_id, ids);
      bg.remove();
      if (!r.queued) { toast(`Nothing to download${r.skipped?.length ? `: ${r.skipped.map((x) => x.why).join(', ')}` : ''}.`); return; }
      toast(`Queued ${r.queued} song${r.queued === 1 ? '' : 's'} from ${e.title}.`);
      queued.set(g.key, { id: r.job?.id, text: `Queued ${r.queued}` });
      drawBody(); watchJobs();
    });
    count();
    bg.append(h('div', { class: 'dialog cmp-dialog', role: 'dialog', 'aria-label': `Get songs from ${e.title}` },
      h('div', { class: 'row', style: { gap: '16px', marginBottom: '12px' } },
        e.thumb ? h('img', { src: e.thumb, alt: '', style: { width: '84px', height: '84px', borderRadius: '10px', objectFit: 'cover' } }) : null,
        h('div', { class: 'stack grow', style: { gap: '2px' } },
          h('span', { class: 'muted small' }, g.section === 'features' ? 'Featured on · ' : 'From YouTube Music · ',
            artistId ? link(`#/ytm/artist/${encodeURIComponent(artistId)}`, artistName, `Open ${artistName} on YouTube Music`) : artistName),
          link(`#/ytm/album/${encodeURIComponent(e.browse_id)}`, h('b', { style: { fontSize: '20px' } }, e.title), 'Open this release on YouTube Music'),
          h('span', { class: 'muted small' }, `${e.year || ''} · you have ${e.have} of ${e.total}`)),
        h('button', { class: 'btn', onclick: () => listen(queue, 0) }, iconLabel('play', 'Listen'))),
      h('div', { class: 'cmp-rows' }, rows),
      h('p', { class: 'muted small' }, 'Saved into the Plex music library. Songs already downloaded before (including your old yt-dlp archive) and clean edits are skipped.'),
      h('div', { class: 'row', style: { justifyContent: 'flex-end' } }, h('button', { class: 'btn', onclick: () => bg.remove() }, 'Cancel'), cta)));
    document.body.append(bg);
  }

  async function watchJobs() {
    if (polling) return;
    polling = true;
    while (root.isConnected && [...queued.values()].some((q) => !q.finished)) {
      await new Promise((r) => setTimeout(r, 3000));
      try {
        const jobs = await api.ytmJobs();
        for (const q of queued.values()) {
          const j = jobs.find((x) => x.id === q.id);
          if (!j || q.finished) continue;
          if (j.state === 'downloading') q.text = `Downloading ${j.done} of ${j.total}`;
          else if (j.state === 'done' || j.state === 'error') {
            q.finished = true;
            q.text = j.error && !j.files ? `Failed: ${j.error}` : `Downloaded ${j.files}. Shows as owned after Plex scans.`;
          }
        }
        drawBody();
      } catch { /* try again next round */ }
    }
    polling = false;
  }

  let timer = null;
  async function poll() {
    clearTimeout(timer);
    try { data = await api.compare(id); } catch (e) { toast(e.message, 'error'); return; }
    drawHead(); drawBody();
    if ((data.state?.running || Date.now() - startedAt < 5000) && root.isConnected) timer = setTimeout(poll, 1500);
  }

  (async () => {
    drawHead(); drawBody();
    await poll();
    if (data && data.connected && !data.checked_at && !data.state?.running) check();   // first time: check live
  })();
  return root;
}
