import { api, ytmPlayUrl } from '../api.js';
import { h, toast } from '../ui.js';
import { pauseForPreview, getAudio } from '../player.js';

// Listening to YouTube Music songs here is separate from the main queue: nothing is saved or logged.
const ear = new Audio();
let earQueue = [];
let earAt = 0;
const earBar = h('div', { class: 'earbar', hidden: true });
const earText = h('span', { class: 'grow ellipsis' });
const earPlay = h('button', { class: 'btn small', onclick: () => (ear.paused ? ear.play() : ear.pause()) }, '⏸');
const earNext = h('button', { class: 'btn small', onclick: () => earGo(earAt + 1) }, '⏭');
const earStop = h('button', { class: 'btn small', onclick: () => earEnd() }, '✕');
earBar.append(earText, earPlay, earNext, earStop);
function earEnd() { ear.pause(); ear.removeAttribute('src'); earQueue = []; earBar.hidden = true; }
function earGo(i) {
  if (i >= earQueue.length) return earEnd();
  earAt = i;
  const t = earQueue[i];
  pauseForPreview();
  ear.src = ytmPlayUrl(t.video_id);
  ear.play().catch(() => {});
  earBar.hidden = false;
  earText.textContent = `Listening: ${t.title}${t.artist ? ' · ' + t.artist : ''}${earQueue.length > 1 ? `  (${i + 1}/${earQueue.length})` : ''}`;
}
ear.addEventListener('play', () => { earPlay.textContent = '⏸'; });
ear.addEventListener('pause', () => { earPlay.textContent = '▶'; });
ear.addEventListener('ended', () => earGo(earAt + 1));
ear.addEventListener('error', () => { if (!ear.src) return; toast(`Could not play "${earQueue[earAt]?.title}" from YouTube Music`, 'error'); earGo(earAt + 1); });
getAudio().addEventListener('play', () => { if (!ear.paused) ear.pause(); });

// Songs, albums and playlists from YouTube Music, with one tap to download what you do not have.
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
  root.append(earBar, tabs, jobs, body);

  const card = (it) => {
    const btn = h('button', { class: 'btn small' + (it.in_library ? '' : ' primary') }, it.in_library ? 'In your library' : (it.kind === 'song' ? 'Download' : 'Download all'));
    const note = h('div', { class: 'small muted' });
    const listen = h('button', { class: 'btn small' }, '▶ Play');
    listen.onclick = async () => {
      if (it.kind === 'song' && it.video_id) { earQueue = [{ video_id: it.video_id, title: it.title, artist: it.artist }]; return earGo(0); }
      listen.disabled = true; listen.textContent = 'Loading…';
      try {
        const t = await api.ytmTracks({ kind: it.kind, title: it.title, artist: it.artist || '', album: it.album || (it.kind === 'album' ? it.title : ''), year: it.year ? Number(it.year) : null,
          video_id: it.video_id || null, browse_id: it.browse_id || null, playlist_id: it.playlist_id || null, thumb: it.thumb || null });
        if (!t.length) toast('Nothing to play there', 'error'); else { earQueue = t; earGo(0); }
      } catch (e) { toast(e.message, 'error'); }
      listen.disabled = false; listen.textContent = '▶ Play';
    };
    btn.onclick = async () => {
      btn.disabled = true; btn.textContent = 'Queuing…';
      try {
        const r = await api.ytmDownload({ kind: it.kind, title: it.title, artist: it.artist || '', album: it.album || (it.kind === 'album' ? it.title : ''), year: it.year ? Number(it.year) : null,
          video_id: it.video_id || null, browse_id: it.browse_id || null, playlist_id: it.playlist_id || null, thumb: it.thumb || null });
        btn.textContent = r.queued ? `Queued ${r.queued}` : 'Nothing new';
        const sk = r.skipped.length;
        note.textContent = sk ? `${sk} skipped: ${[...new Set(r.skipped.map((x) => x.why))].join(', ')}` : '';
        loadJobs();
      } catch (e) { btn.disabled = false; btn.textContent = 'Download'; toast(e.message, 'error'); }
    };
    const extra = it.kind === 'playlist' ? 'Playlist' : (it.kind === 'album' ? `Album${it.year ? ' · ' + it.year : ''}` : 'Song');
    return h('div', { class: 'ycard' },
      it.thumb ? h('img', { src: it.thumb, loading: 'lazy', referrerpolicy: 'no-referrer' }) : h('div', { class: 'ph' }),
      h('div', { class: 'ellipsis', title: it.title }, it.explicit ? '🔞 ' : '', h('b', null, it.title)),
      h('div', { class: 'muted small ellipsis' }, [it.artist, extra].filter(Boolean).join(' · ')),
      h('div', { class: 'row' }, listen, btn), note,
      it.dismissable ? h('button', { class: 'btn small', onclick: async (e) => { await api.ytmDismiss(it.browse_id); e.currentTarget.closest('.ycard').remove(); } }, 'Hide') : null);
  };

  const show = async () => {
    body.replaceChildren(h('p', { class: 'muted' }, tab === 'new' ? 'Looking…' : 'Loading your YouTube Music feed… this can take a few seconds.'));
    try {
      if (tab === 'for-you') {
        const r = await api.ytmDiscover();
        body.replaceChildren(...r.shelves.map((sh) => h('div', { class: 'stack' }, h('h3', null, sh.title), h('div', { class: 'ygrid' }, ...sh.items.map(card)))));
        if (!r.shelves.length) body.append(h('p', { class: 'muted' }, 'YouTube Music returned nothing. Try again in a minute.'));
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
