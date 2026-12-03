import { api } from '../api.js';
import { h, toast, guard, debounce } from '../ui.js';
import { artImg } from '../components.js';
import * as P from '../player.js';

async function toJpeg(file) {
  const bmp = await createImageBitmap(file);
  const s = Math.min(1, 1200 / Math.max(bmp.width, bmp.height));
  const c = document.createElement('canvas');
  c.width = Math.round(bmp.width * s); c.height = Math.round(bmp.height * s);
  c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
  return new Promise((res) => c.toBlob(res, 'image/jpeg', 0.92));
}

export default async function ({ params: [id] }) {
  const [t, track] = await Promise.all([api.trackTags(id), api.track(id)]);
  const tags = t.tags || {}, sug = t.suggested || {};
  const root = h('div', { class: 'stack', style: { maxWidth: '760px' } },
    h('div', { class: 'row' }, h('a', { href: '#/home', onclick: (e) => { e.preventDefault(); history.back(); }, class: 'muted' }, '‹ Back'), h('h2', { style: { margin: 0 } }, 'Edit tags and cover')),
    h('div', { class: 'muted small mono' }, t.path));
  if (!t.found) root.append(h('p', { class: 'err' }, 'This file is not visible to the backend. Mount the music folder and set MUSIC_HOST_PATH.'));
  else if (!t.writable) root.append(h('p', { class: 'err' }, 'This file is read-only for the backend.'));

  const dl = (name) => h('datalist', { id: name });
  const dlArtist = dl('dl-artist'), dlAlbum = dl('dl-album');
  const field = (label, key, list) => {
    const input = h('input', { type: 'text', value: tags[key] ?? '', list });
    return [h('label', { class: 'field' }, h('span', null, label), input), input];
  };
  const [fTitle, iTitle] = field('Title', 'title');
  const [fArtist, iArtist] = field('Artist', 'artist', 'dl-artist');
  const [fAA, iAA] = field('Album artist', 'albumartist', 'dl-artist');
  const [fAlbum, iAlbum] = field('Album', 'album', 'dl-album');
  const iNum = h('input', { type: 'number', value: String(tags.tracknumber ?? '').split('/')[0] });
  let albums = [];
  const suggest = debounce(async (kind, q) => {
    if (q.trim().length < 2) return;
    try {
      const r = await api.search(q.trim());
      if (kind === 'artist') dlArtist.replaceChildren(...r.artists.map((a) => h('option', { value: a.name })));
      else { albums = r.albums; dlAlbum.replaceChildren(...r.albums.map((a) => h('option', { value: a.title }, a.artist))); }
    } catch { /* ignore */ }
  }, 250);
  iArtist.addEventListener('input', () => suggest('artist', iArtist.value));
  iAA.addEventListener('input', () => suggest('artist', iAA.value));
  iAlbum.addEventListener('input', () => {
    suggest('album', iAlbum.value);
    const a = albums.find((x) => x.title === iAlbum.value);
    if (a && a.artist) { iArtist.value = a.artist; iAA.value = a.artist; } // picking one of your albums fills in its artist
  });

  const fillSug = h('button', { class: 'btn' }, 'Use folder / file name suggestion');
  fillSug.onclick = () => { if (sug.title) iTitle.value = sug.title; if (sug.artist) iArtist.value = sug.artist; if (sug.albumartist) iAA.value = sug.albumartist; if (sug.album) iAlbum.value = sug.album; if (sug.tracknumber) iNum.value = sug.tracknumber; };
  const backup = h('input', { type: 'checkbox' });
  const result = h('p', { class: 'ok' });
  const save = h('button', { class: 'btn primary' }, 'Save to file');
  let batch = null;
  save.onclick = guard(save, async () => {
    if (!backup.checked) { toast('Tick the backup box first.', 'error'); return; }
    const c = { track_id: id, artist: iArtist.value || null, albumartist: iAA.value || null, album: iAlbum.value || null,
      title: iTitle.value || null, tracknumber: iNum.value ? Number(iNum.value) : null };
    const r = await api.applyTags([c], true);
    batch = r.batch_id;
    result.replaceChildren(r.written ? 'Saved. Plex is rescanning. ' : 'Nothing to change. ',
      r.written ? h('button', { class: 'btn small', onclick: async () => { await api.undoTags(batch); result.textContent = 'Restored.'; } }, 'Undo') : '');
    if (r.written) P.replaceTrack({ ...track, title: c.title || track.title, artist: c.artist || track.artist, album: c.album || track.album });
  });
  root.append(dlArtist, dlAlbum, h('div', { class: 'stack' }, fTitle, fArtist, fAA, fAlbum, h('label', { class: 'field' }, h('span', null, 'Track number'), iNum)),
    t.suggested && Object.keys(sug).length ? fillSug : null,
    h('label', { class: 'row' }, backup, 'I have backed up my music folder'), save, result);

  // cover art
  const coverBox = h('div', { class: 'card stack' }, h('b', null, 'Cover'));
  let blob = null;
  const preview = h('div', { class: 'row' }, h('div', null, h('div', { class: 'muted small' }, 'Now'), artImg(track.thumb, 300, 'art', 120)));
  const file = h('input', { type: 'file', accept: 'image/*' });
  const scopeAlbum = h('input', { type: 'radio', name: 'scope', checked: true });
  const scopeSong = h('input', { type: 'radio', name: 'scope' });
  const saveCover = h('button', { class: 'btn primary', disabled: true }, 'Save cover to files');
  const coverMsg = h('p', { class: 'ok' });
  file.onchange = async () => {
    if (!file.files[0]) return;
    blob = await toJpeg(file.files[0]);
    const img = h('img', { class: 'art', style: { width: '120px', height: '120px', borderRadius: '10px' }, src: URL.createObjectURL(blob) });
    preview.querySelector('.new')?.remove();
    preview.append(h('div', { class: 'new' }, h('div', { class: 'muted small' }, 'New'), img));
    saveCover.disabled = false;
  };
  let artBatch = null;
  saveCover.onclick = guard(saveCover, async () => {
    if (!backup.checked) { toast('Tick the backup box above first.', 'error'); return; }
    const r = await api.uploadArt(id, blob, scopeAlbum.checked ? 'album' : 'track', true);
    artBatch = r.batch_id;
    coverMsg.replaceChildren(r.written ? `Saved to ${r.written} file(s).${r.poster ? ' Plex updated.' : ' Plex is rescanning.'} ` : `Nothing was written. ${r.errors?.[0]?.error || ''}`,
      r.written ? h('button', { class: 'btn small', onclick: async () => { await api.undoArt(artBatch); coverMsg.textContent = 'Original cover restored.'; } }, 'Undo') : '');
    api.refreshLibrary().catch(() => {});
    try { P.replaceTrack(await api.track(id)); } catch { /* ignore */ }
  });
  coverBox.append(preview, file,
    h('div', { class: 'row' }, h('label', { class: 'row' }, scopeAlbum, 'Whole album'), h('label', { class: 'row' }, scopeSong, 'This song only')),
    saveCover, coverMsg);
  root.append(coverBox);
  return root;
}
