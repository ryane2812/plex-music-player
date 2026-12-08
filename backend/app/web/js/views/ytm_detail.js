import { icon, iconLabel } from '../icons.js';
import { api } from '../api.js';
import { h, toast } from '../ui.js';
import { listen } from '../ytmplayer.js';

// Inside a YouTube Music album, playlist, mix or artist: listen to anything, download one song or the lot.
export default async function ({ params: [kind, id] }) {
  const d = await api.ytmOpen(kind, id);
  const root = h('div', { class: 'stack' });
  const body = (t) => ({ kind: 'song', title: t.title, artist: t.artist, album: t.album || d.title || '', video_id: t.video_id, number: t.number || null, explicit: !!t.explicit, thumb: t.thumb || d.thumb || null, year: d.year ? Number(d.year) : null });
  const queue = (tracks) => tracks.map((t) => ({ video_id: t.video_id, title: t.title, artist: t.artist, thumb: t.thumb || d.thumb }));

  const downloadAll = h('button', { class: 'btn primary' }, kind === 'artist' ? 'Download top songs' : 'Download all');
  downloadAll.onclick = async () => {
    downloadAll.disabled = true;
    try {
      let queued = 0, skipped = 0;
      for (const t of d.tracks) { const r = await api.ytmDownload(body(t)); queued += r.queued; skipped += r.skipped.length; }
      downloadAll.textContent = queued ? `Queued ${queued}${skipped ? `, ${skipped} skipped` : ''}` : 'Nothing new';
    } catch (e) { downloadAll.disabled = false; toast(e.message, 'error'); }
  };
  root.append(h('div', { class: 'hero' },
    d.thumb ? h('img', { class: 'art', src: d.thumb, referrerpolicy: 'no-referrer', style: { width: '200px', height: '200px', objectFit: 'cover', borderRadius: kind === 'artist' ? '50%' : '10px' } }) : null,
    h('div', null, h('div', { class: 'muted small' }, kind === 'playlist' ? 'PLAYLIST / MIX' : kind.toUpperCase()), h('h2', null, d.title || '(untitled)'),
      d.artist ? h('div', null, d.artist_id ? h('a', { href: `#/ytm/artist/${d.artist_id}` }, d.artist) : d.artist, d.year ? h('span', { class: 'muted' }, ` · ${d.year}`) : null) : null,
      h('div', { class: 'muted small' }, `${d.tracks.length} songs`),
      d.tracks.length ? h('div', { class: 'row', style: { marginTop: '14px' } },
        h('button', { class: 'btn primary', onclick: () => listen(queue(d.tracks), 0) }, iconLabel('play', 'Play')),
        h('button', { class: 'btn', onclick: () => listen(queue([...d.tracks].sort(() => Math.random() - 0.5)), 0) }, 'Shuffle'),
        downloadAll,
        kind === 'artist' ? h('a', { class: 'btn', href: `#/pull/${encodeURIComponent(d.title)}/${id}` }, 'Get everything I do not have…') : null) : null)));

  if (d.tracks.length) {
    root.append(h('h3', null, kind === 'artist' ? 'Top songs' : 'Songs'));
    d.tracks.forEach((t, i) => {
      const dl = h('button', { class: 'btn small' + (t.in_library ? '' : ' primary') }, t.in_library ? 'In your library' : 'Download');
      dl.disabled = !!t.in_library;
      dl.onclick = async () => {
        dl.disabled = true; dl.textContent = 'Queuing…';
        try { const r = await api.ytmDownload(body(t)); dl.textContent = r.queued ? 'Queued' : 'Skipped: ' + (r.skipped[0] ? r.skipped[0].why : 'nothing new'); }
        catch (e) { dl.disabled = false; dl.textContent = 'Download'; toast(e.message, 'error'); }
      };
      root.append(h('div', { class: 'row small ytrack' },
        h('button', { class: 'btn small', title: 'Play from here', onclick: () => listen(queue(d.tracks), i) }, icon('play', 20)),
        h('span', { class: 'muted', style: { width: '2em', textAlign: 'right' } }, t.number || i + 1),
        h('span', { class: 'grow ellipsis' }, t.explicit ? h('span', { class: 'flagmark', title: 'Explicit' }, icon('explicit', 18)) : null, t.title, kind !== 'album' && t.artist ? h('span', { class: 'muted' }, ' · ', t.artist_id ? h('a', { href: `#/ytm/artist/${t.artist_id}` }, t.artist) : t.artist) : null),
        h('span', { class: 'muted' }, t.duration || ''), dl));
    });
  }
  for (const sec of d.sections) {
    root.append(h('h3', null, sec.title), h('div', { class: 'ygrid' }, ...sec.items.map((it) => {
      const target = it.kind === 'album' ? `#/ytm/album/${it.browse_id}` : `#/ytm/playlist/${it.playlist_id || it.browse_id}`;
      return h('div', { class: 'ycard' }, h('a', { href: target }, it.thumb ? h('img', { src: it.thumb, loading: 'lazy', referrerpolicy: 'no-referrer' }) : h('div', { class: 'ph' })),
        h('div', { class: 'ellipsis' }, h('a', { href: target }, h('b', null, it.title))), h('div', { class: 'muted small' }, [it.year, it.in_library ? 'In your library' : ''].filter(Boolean).join(' · ')));
    })));
  }
  if (!d.tracks.length && !d.sections.length) root.append(h('p', { class: 'muted' }, 'YouTube Music returned nothing for this one.'));
  return root;
}
