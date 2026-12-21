// One YouTube Music card (song, album, playlist or artist): cover, title, Play preview and Download.
// Used by Discover and by the new-release rows on Home.
import { icon, iconLabel } from './icons.js';
import { api } from './api.js';
import { h, toast, openMenu } from './ui.js';
import { listen as earListen } from './ytmplayer.js';

const asItem = (it) => ({ kind: it.kind, title: it.title, artist: it.artist || '', album: it.album || (it.kind === 'album' ? it.title : ''), year: it.year ? Number(it.year) : null,
  video_id: it.video_id || null, browse_id: it.browse_id || null, playlist_id: it.playlist_id || null, thumb: it.thumb || null });

// opts.onQueued(): a download was queued (Discover refreshes its job list)
// opts.onHide(it, cardEl): show a Hide button (new releases); opts.onUnwatch(it): show "Stop watching <artist>"
export function ytCard(it, opts = {}) {
  const btn = h('button', { class: 'btn small' + (it.in_library ? '' : ' primary') }, it.in_library ? 'In library' : 'Download');
  btn.title = it.in_library ? 'Already in your library' : (it.kind === 'song' ? 'Download this song' : 'Download every song on it');
  const note = h('div', { class: 'small muted' });
  const listen = h('button', { class: 'btn small' }, iconLabel('play', 'Play', 18));
  listen.onclick = async () => {
    if (it.kind === 'song' && it.video_id) return earListen([{ video_id: it.video_id, title: it.title, artist: it.artist, thumb: it.thumb }]);
    listen.disabled = true; listen.textContent = 'Loading…';
    try {
      const t = await api.ytmTracks(asItem(it));
      if (!t.length) toast('Nothing to play there', 'error'); else earListen(t);
    } catch (e) { toast(e.message, 'error'); }
    listen.disabled = false; listen.replaceChildren(iconLabel('play', 'Play', 18));
  };
  btn.onclick = async () => {
    btn.disabled = true; btn.textContent = 'Queuing…';
    try {
      const r = await api.ytmDownload({ ...asItem(it), explicit: !!it.explicit });
      btn.textContent = r.queued ? `Queued ${r.queued}` : 'Nothing new';
      const sk = r.skipped.length;
      note.textContent = sk ? `${sk} skipped: ${[...new Set(r.skipped.map((x) => x.why))].join(', ')}` : '';
      if (opts.onQueued) opts.onQueued(r); else if (r.queued) toast(`Downloading ${r.queued} song${r.queued === 1 ? '' : 's'}. Progress is on the Discover page.`);
    } catch (e) { btn.disabled = false; btn.textContent = 'Download'; toast(e.message, 'error'); }
  };
  const target = it.kind === 'album' ? `#/ytm/album/${it.browse_id}` : it.kind === 'artist' ? `#/ytm/artist/${it.browse_id}` : it.kind === 'playlist' ? `#/ytm/playlist/${it.playlist_id || it.browse_id}` : (it.album && it.browse_id ? `#/ytm/album/${it.browse_id}` : null);
  const what = it.type || (it.kind === 'album' ? 'Album' : '');
  const extra = it.kind === 'artist' ? 'Artist' : it.kind === 'playlist' ? 'Playlist' : (it.kind === 'album' ? `${what}${it.year ? ' · ' + it.year : ''}` : 'Song');
  const im = it.thumb ? h('img', { src: it.thumb, loading: 'lazy', referrerpolicy: 'no-referrer' }) : h('div', { class: 'ph' });
  const card = h('div', { class: 'ycard' },
    target ? h('a', { href: target }, im) : im,
    h('div', { style: { display: 'flex', alignItems: 'center', gap: '4px', minWidth: '0' } },
      h('div', { class: 'ellipsis', style: { flex: '1', minWidth: '0' }, title: it.title }, it.explicit ? h('span', { class: 'flagmark', title: 'Explicit' }, icon('explicit', 18)) : null, target ? h('a', { href: target }, h('b', null, it.title)) : h('b', null, it.title)),
      moreButton(it, opts, () => card)),
    h('div', { class: 'muted small ellipsis', title: [it.artist, extra].filter(Boolean).join(' · ') }, it.artist_id && it.kind !== 'artist' ? h('span', null, h('a', { href: `#/ytm/artist/${it.artist_id}` }, it.artist), extra ? ' · ' + extra : '') : [it.artist, extra].filter(Boolean).join(' · ')),
    it.found ? h('div', { class: 'muted small' }, `Found ${new Date(it.found + 'T12:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}`) : null,
    it.kind === 'artist' ? h('a', { class: 'btn small primary', href: target }, 'Open') : h('div', { class: 'row' }, listen, btn), note);
  return card;
}

// the three-dot menu on a new-release card: Hide, Stop watching <artist>
function moreButton(it, opts, getCard) {
  if (!opts.onHide && !opts.onUnwatch) return null;
  const items = [];
  if (opts.onHide) items.push({ ic: 'close', label: 'Hide this release', run: async () => { try { await api.ytmDismiss(it.browse_id); opts.onHide(it, getCard()); } catch (e) { toast(e.message, 'error'); } } });
  if (opts.onUnwatch && it.artist) items.push({ ic: 'removeartist', label: `Stop watching ${it.artist}`, run: async () => { try { await api.ytmSetWatch(it.artist, false); toast(`Stopped watching ${it.artist}. Turn it back on in Settings or on their artist page.`); opts.onUnwatch(it); } catch (e) { toast(e.message, 'error'); } } });
  return h('button', { class: 'icon ic', title: 'Hide, or stop watching this artist', style: { flex: 'none', margin: '-4px -4px -4px 0' }, onclick: (e) => { e.stopPropagation(); const r = e.currentTarget.getBoundingClientRect(); openMenu(r.left + 260 < innerWidth ? r.left : r.right - 260, r.bottom, items); } }, icon('more', 22));
}
