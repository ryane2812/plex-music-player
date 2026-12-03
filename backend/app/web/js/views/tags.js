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
    h('div', { class: 'row' }, h('a', { href: '#/home', onclick: (e) => { e.preventDefault(); history.back(); }, class: 'muted' }, '‹ Back'), h('h2', { style: { margin: 0 } }, 'Edit')),
    h('div', { class: 'muted small mono' }, t.path));
  if (!t.found) root.append(h('p', { class: 'err' }, 'This file is not visible to the backend. Mount the music folder and set MUSIC_HOST_PATH.'));
  else if (!t.writable) root.append(h('p', { class: 'err' }, 'This file is read-only for the backend.'));

  const dlArtist = h('datalist', { id: 'dl-artist' }), dlAlbum = h('datalist', { id: 'dl-album' });
  const field = (label, value, type = 'text', list) => {
    const input = h('input', { type, value: value ?? '', list, autocomplete: 'off' });
    return [h('label', { class: 'field' }, h('span', null, label), input), input];
  };
  const num = (v) => String(v ?? '').split('/')[0];
  const [fAA, iAA] = field('Album artist', tags.albumartist, 'text', 'dl-artist');
  const [fAlbum, iAlbum] = field('Album', tags.album, 'text', 'dl-album');
  const [fTitle, iTitle] = field('Title', tags.title);
  const [fNum, iNum] = field('Track', num(tags.tracknumber), 'number');
  const [fDisc, iDisc] = field('Disc', num(tags.discnumber) || '1', 'number');
  const [fArtist, iArtist] = field('Artist', tags.artist, 'text', 'dl-artist');
  if (sug.title && !tags.title) iTitle.value = sug.title;

  let curId = id; // changes if saving moves the file (Plex gives it a new id)
  let albums = [], artists = [], artistAlbums = [];
  // once an artist from your library is typed or picked, the album box offers that artist's albums
  async function loadArtistAlbums(name) {
    const n = (name || '').trim();
    if (!n) return;
    try {
      let a = artists.find((x) => x.name.toLowerCase() === n.toLowerCase());
      if (!a && n.length >= 2) a = (await api.search(n)).artists.find((x) => x.name.toLowerCase() === n.toLowerCase());
      if (!a) return;
      artistAlbums = await api.artistAlbums(a.id);
      dlAlbum.replaceChildren(...artistAlbums.map((x) => h('option', { value: x.title }, n)));
    } catch { /* optional */ }
  }
  const loadArtistAlbumsSoon = debounce(loadArtistAlbums, 400);
  const suggest = debounce(async (kind, q) => { // matches from your own library as you type
    if (q.trim().length < 2) return;
    try {
      const r = await api.search(q.trim());
      if (kind === 'artist') { artists = r.artists; dlArtist.replaceChildren(...r.artists.map((a) => h('option', { value: a.name }))); }
      else { albums = r.albums; dlAlbum.replaceChildren(...r.albums.map((a) => h('option', { value: a.title }, a.artist))); }
    } catch { /* suggestions are optional */ }
  }, 200);
  iAA.addEventListener('input', () => { suggest('artist', iAA.value); loadArtistAlbumsSoon(iAA.value); });
  iArtist.addEventListener('input', () => { suggest('artist', iArtist.value); if (!iAA.value.trim()) loadArtistAlbumsSoon(iArtist.value); });
  iAA.addEventListener('change', () => loadArtistAlbums(iAA.value));
  iAlbum.addEventListener('focus', () => { if (!iAlbum.value && (iAA.value || iArtist.value)) loadArtistAlbums(iAA.value || iArtist.value); });
  iAlbum.addEventListener('input', () => {
    suggest('album', iAlbum.value);
    const a = albums.find((x) => x.title === iAlbum.value); // picking one of your albums fills in its artist
    if (a && a.artist) { iAA.value = a.artist; iArtist.value = a.artist; refresh(); }
  });
  const where = h('div', { class: 'card small stack' });
  const moveBox = h('input', { type: 'checkbox', checked: true });
  const backup = h('input', { type: 'checkbox' });
  const result = h('p', { class: 'ok' });
  const form = () => ({ track_id: id, albumartist: iAA.value.trim() || null, album: iAlbum.value.trim() || null,
    title: iTitle.value.trim() || null, artist: iArtist.value.trim() || null,
    tracknumber: iNum.value ? Number(iNum.value) : null, discnumber: iDisc.value ? Number(iDisc.value) : null, move: moveBox.checked });
  const refresh = debounce(async () => {
    try {
      const r = await api.editPreview(form());
      where.replaceChildren(
        r.to ? h('div', null, h('div', { class: 'muted' }, 'The file moves from'), h('div', { class: 'mono' }, r.from), h('div', { class: 'muted' }, 'to'), h('div', { class: 'mono ok' }, r.to))
          : h('div', { class: 'muted' }, r.move_status && r.move_status !== 'ok' ? `The file stays where it is (${r.move_status}).` : 'The file stays where it is.'));
    } catch (e) { where.replaceChildren(h('div', { class: 'muted' }, 'Could not work out the new location: ' + e.message)); }
  }, 350);
  for (const i of [iAA, iAlbum, iTitle, iNum, iDisc, iArtist]) i.addEventListener('input', refresh);
  moveBox.addEventListener('change', refresh);
  refresh();

  const fillSug = h('button', { class: 'btn' }, 'Use folder / file name suggestion');
  fillSug.onclick = () => {
    if (sug.title) iTitle.value = sug.title; if (sug.artist) iArtist.value = sug.artist;
    if (sug.albumartist) iAA.value = sug.albumartist; if (sug.album) iAlbum.value = sug.album;
    if (sug.tracknumber) iNum.value = sug.tracknumber; refresh();
  };
  const save = h('button', { class: 'btn primary' }, 'Save');
  save.onclick = guard(save, async () => {
    if (!backup.checked) { toast('Tick the backup box first.', 'error'); return; }
    result.textContent = 'Saving and moving the file. This can take up to a minute while Plex catches up…';
    const c = form();
    const r = await api.editApply(c);
    if (r.errors?.length) { result.replaceChildren(h('span', { class: 'err' }, r.errors[0].error || String(r.errors[0]))); return; }
    result.replaceChildren(r.moved ? `Saved and moved to ${r.to}. ` : 'Saved. ', r.settled ? '' : 'Plex is still catching up; the song will relink itself shortly. ',
      h('button', { class: 'btn small', onclick: async () => { await api.editUndo(r.tag_batch, r.rename_batch); result.textContent = 'Put back the way it was.'; } }, 'Undo'));
    api.refreshLibrary().catch(() => {});
    let nt = { ...track, id: r.track_id, title: c.title || track.title, artist: c.artist || c.albumartist || track.artist, album: c.album || track.album };
    try { nt = await api.track(r.track_id); } catch { /* Plex may not have it yet; keep the edited names */ }
    curId = r.track_id;
    P.replaceTrack(nt, id);
  });

  root.append(dlArtist, dlAlbum, h('div', { class: 'stack' }, fAA, fAlbum, fTitle,
      h('div', { class: 'row' }, h('div', { class: 'grow' }, fNum), h('div', { class: 'grow' }, fDisc)), fArtist, Object.keys(sug).length ? fillSug : null),
    h('label', { class: 'row' }, moveBox, 'Move the file to match (Artist / Album / 01 - Title)'), where,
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
    const r = await api.uploadArt(curId, blob, scopeAlbum.checked ? 'album' : 'track', true);
    artBatch = r.batch_id;
    coverMsg.replaceChildren(r.written ? `Saved to ${r.written} file(s).${r.poster ? ' Plex updated.' : ' Plex is rescanning.'} ` : `Nothing was written. ${r.errors?.[0]?.error || ''}`,
      r.written ? h('button', { class: 'btn small', onclick: async () => { await api.undoArt(artBatch); coverMsg.textContent = 'Original cover restored.'; } }, 'Undo') : '');
    api.refreshLibrary().catch(() => {});
    try { P.replaceTrack(await api.track(curId)); } catch { /* ignore */ }
  });
  coverBox.append(preview, file,
    h('div', { class: 'row' }, h('label', { class: 'row' }, scopeAlbum, 'Whole album'), h('label', { class: 'row' }, scopeSong, 'This song only')),
    saveCover, coverMsg);
  root.append(coverBox);
  return root;
}
