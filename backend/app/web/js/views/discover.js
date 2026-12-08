import { icon, iconLabel } from '../icons.js';
import { api } from '../api.js';
import { h, toast } from '../ui.js';
import { listen as earListen } from '../ytmplayer.js';

export default async function () {
  const root = h('div', { class: 'stack' }, h('h2', null, 'Discover'));
  let st;
  try { st = await api.ytmStatus(); } catch (e) { root.append(h('p', { class: 'err' }, e.message)); return root; }
  if (!st.connected) {
    root.append(h('p', { class: 'muted' }, 'Connect your YouTube Music account first.'), h('a', { class: 'btn primary', href: '#/settings' }, 'Open Settings'));
    return root;
  }
  let tab = 'for-you';
  const jobs = h('div', { class: 'stack' });
  const body = h('div', { class: 'stack' });
  const tabs = h('div', { class: 'chips' });
  const chip = (key, label) => h('button', { class: 'btn' + (tab === key ? ' sel' : ''), onclick: (e) => { tab = key; [...tabs.children].forEach((c) => c.classList.remove('sel')); e.currentTarget.classList.add('sel'); show(); } }, label);
  tabs.append(chip('for-you', 'For you'), chip('new', 'New from your artists'));
  const diag = h('pre', { class: 'small muted', style: { whiteSpace: 'pre-wrap' } });
  const diagBtn = h('button', { class: 'btn small', title: 'Shows which YouTube account these settings are signed in to and what it returns' }, 'Not your feed? Check connection');
  diagBtn.onclick = async () => { diagBtn.disabled = true; diag.textContent = 'Checking…'; try { diag.textContent = JSON.stringify(await api.ytmDiagnose(), null, 1); } catch (e) { diag.textContent = e.message; } diagBtn.disabled = false; };
  root.append(tabs, jobs, h('div', { class: 'row' }, diagBtn), diag, body);

  const card = (it) => {
    const btn = h('button', { class: 'btn small' + (it.in_library ? '' : ' primary') }, it.in_library ? 'In your library' : (it.kind === 'song' ? 'Download' : 'Download all'));
    const note = h('div', { class: 'small muted' });
    const listen = h('button', { class: 'btn small' }, iconLabel('play', 'Play', 18));
    listen.onclick = async () => {
      if (it.kind === 'song' && it.video_id) return earListen([{ video_id: it.video_id, title: it.title, artist: it.artist, thumb: it.thumb }]);
      listen.disabled = true; listen.textContent = 'Loading…';
      try {
        const t = await api.ytmTracks({ kind: it.kind, title: it.title, artist: it.artist || '', album: it.album || (it.kind === 'album' ? it.title : ''), year: it.year ? Number(it.year) : null,
          video_id: it.video_id || null, browse_id: it.browse_id || null, playlist_id: it.playlist_id || null, thumb: it.thumb || null });
        if (!t.length) toast('Nothing to play there', 'error'); else earListen(t);
      } catch (e) { toast(e.message, 'error'); }
      listen.disabled = false; listen.replaceChildren(iconLabel('play', 'Play', 18));
    };
    btn.onclick = async () => {
      btn.disabled = true; btn.textContent = 'Queuing…';
      try {
        const r = await api.ytmDownload({ kind: it.kind, title: it.title, artist: it.artist || '', album: it.album || (it.kind === 'album' ? it.title : ''), year: it.year ? Number(it.year) : null,
          video_id: it.video_id || null, browse_id: it.browse_id || null, playlist_id: it.playlist_id || null, thumb: it.thumb || null, explicit: !!it.explicit });
        btn.textContent = r.queued ? `Queued ${r.queued}` : 'Nothing new';
        const sk = r.skipped.length;
        note.textContent = sk ? `${sk} skipped: ${[...new Set(r.skipped.map((x) => x.why))].join(', ')}` : '';
        loadJobs();
      } catch (e) { btn.disabled = false; btn.textContent = 'Download'; toast(e.message, 'error'); }
    };
    const target = it.kind === 'album' ? `#/ytm/album/${it.browse_id}` : it.kind === 'artist' ? `#/ytm/artist/${it.browse_id}` : it.kind === 'playlist' ? `#/ytm/playlist/${it.playlist_id || it.browse_id}` : (it.album && it.browse_id ? `#/ytm/album/${it.browse_id}` : null);
    const extra = it.kind === 'artist' ? 'Artist' : it.kind === 'playlist' ? 'Playlist' : (it.kind === 'album' ? `Album${it.year ? ' · ' + it.year : ''}` : 'Song');
    return h('div', { class: 'ycard' },
      (() => { const im = it.thumb ? h('img', { src: it.thumb, loading: 'lazy', referrerpolicy: 'no-referrer' }) : h('div', { class: 'ph' }); return target ? h('a', { href: target }, im) : im; })(),
      h('div', { class: 'ellipsis', title: it.title }, it.explicit ? h('span', { class: 'flagmark', title: 'Explicit' }, icon('explicit', 18)) : null, target ? h('a', { href: target }, h('b', null, it.title)) : h('b', null, it.title)),
      h('div', { class: 'muted small ellipsis' }, it.artist_id && it.kind !== 'artist' ? h('span', null, h('a', { href: `#/ytm/artist/${it.artist_id}` }, it.artist), extra ? ' · ' + extra : '') : [it.artist, extra].filter(Boolean).join(' · ')),
      it.kind === 'artist' ? h('a', { class: 'btn small primary', href: target }, 'Open') : h('div', { class: 'row' }, listen, btn), note,
      it.dismissable ? h('button', { class: 'btn small', onclick: async (e) => { await api.ytmDismiss(it.browse_id); e.currentTarget.closest('.ycard').remove(); } }, 'Hide') : null);
  };

  const show = async () => {
    body.replaceChildren(h('p', { class: 'muted' }, tab === 'new' ? 'Looking…' : 'Loading your YouTube Music feed… this can take a few seconds.'));
    try {
      if (tab === 'for-you') {
        const r = await api.ytmDiscover();
        const who = h('p', { class: 'muted small' }, (r.account ? `Signed in to YouTube Music as ${r.account}. ` : '') + (r.hidden && r.hidden.length ? `Hid YouTube's general shelves (${r.hidden.join(', ')}). ` : '') + `Shelves shown: ${r.shelves.map((s) => s.title).join(', ') || 'none'}.`);
        body.replaceChildren(who, ...r.shelves.map((sh) => h('div', { class: 'stack' }, h('h3', null, sh.title), h('div', { class: 'ygrid' }, ...sh.items.map(card)))));
        if (!r.shelves.length) body.append(h('p', { class: 'muted' }, 'YouTube Music gave no shelves made for you. If the name above is not your account, paste fresh headers in Settings while signed in to the right one.'));
      } else {
        const r = await api.ytmNew();
        const running = r.status && r.status.running;
        const refresh = h('button', { class: 'btn' }, running ? `Checking artists… ${r.status.done} of ${r.status.total}` : 'Look for new releases now');
        refresh.disabled = !!running;
        refresh.onclick = async () => { await api.ytmNewRefresh(); toast('Looking through the artists you play. This takes a few minutes.'); setTimeout(show, 3000); };
        body.replaceChildren(h('p', { class: 'muted small' }, 'New songs and albums from this year by the artists you play most, that are not in your library yet.' + (r.status && r.status.error ? ' Last problem: ' + r.status.error : '')), refresh,
          h('div', { class: 'ygrid' }, ...r.items.map((it) => card({ ...it, dismissable: true }))));
        if (!r.items.length) body.append(h('p', { class: 'muted' }, running ? 'Still looking…' : 'Nothing found yet. Press the button to check.'));
        if (running) setTimeout(() => { if (root.isConnected && tab === 'new') show(); }, 5000);
      }
    } catch (e) { body.replaceChildren(h('p', { class: 'err' }, e.message)); }
  };

  const loadJobs = async () => {
    if (!root.isConnected) return;
    try {
      const list = await api.ytmJobs();
      jobs.replaceChildren(...(list.length ? [h('b', null, 'Downloads')] : []), ...list.slice(0, 6).map((j) => h('div', { class: 'row small' },
        h('span', { class: 'grow ellipsis' }, j.title), h('span', { class: j.state === 'error' ? 'err' : 'muted' },
          j.state === 'done' ? `Done, ${j.files} new file${j.files === 1 ? '' : 's'}${j.skipped ? `, ${j.skipped} skipped` : ''}${j.error ? ' (' + j.error + ')' : ''}` : j.state === 'error' ? 'Failed: ' + j.error : `${j.done} of ${j.total}`))));
      if (list.some((j) => j.state === 'queued' || j.state === 'downloading')) setTimeout(loadJobs, 4000);
    } catch { /* offline */ }
  };
  loadJobs();
  show();
  return root;
}
