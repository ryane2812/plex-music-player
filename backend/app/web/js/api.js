// Everything the web app asks the backend. The page is served by the backend, so addresses are relative.
const KEY = 'pmp_key';
export const getKey = () => localStorage.getItem(KEY) || '';
export const setKey = (k) => localStorage.setItem(KEY, k);
export const clearKey = () => localStorage.removeItem(KEY);
const enc = encodeURIComponent;

export class ApiError extends Error {
  constructor(status, msg) { super(msg); this.status = status; }
}

async function call(method, path, body, raw) {
  const headers = { 'X-API-Key': getKey() };
  let payload;
  if (raw) { payload = raw.body; headers['Content-Type'] = raw.type; }
  else if (body !== undefined) { payload = JSON.stringify(body); headers['Content-Type'] = 'application/json'; }
  const r = await fetch(path, { method, headers, body: payload });
  if (!r.ok) {
    let detail = '';
    try { detail = (await r.json()).detail || ''; } catch { /* not json */ }
    throw new ApiError(r.status, r.status === 401 ? 'Wrong API key' : (detail || `HTTP ${r.status}`));
  }
  const text = await r.text();
  return text ? JSON.parse(text) : null;
}
const get = (p) => call('GET', p);
const post = (p, b) => call('POST', p, b === undefined ? {} : b);

export const streamUrl = (id) => `/play/${id}?key=${enc(getKey())}`;
export const ytmPlayUrl = (vid) => `/ytm/play/${enc(vid)}?key=${enc(getKey())}`;
export const artUrl = (thumb, size = 300) => (thumb ? `/art?path=${enc(thumb)}&size=${size}&key=${enc(getKey())}` : null);

const cache = new Map();
async function cached(key, ttlMs, fn) {
  const hit = cache.get(key);
  if (hit && Date.now() - hit.t < ttlMs) return hit.v;
  const v = await fn();
  cache.set(key, { t: Date.now(), v });
  return v;
}
export const clearCache = () => cache.clear();

// big pages: each page is a round trip to the server (and the server's to Plex), so a few large ones beat many small ones
async function allPages(path, size = 2000) {
  const out = [];
  for (let offset = 0; ; offset += size) {
    const page = await get(`${path}?offset=${offset}&limit=${size}`);
    out.push(...page);
    if (page.length < size) return out;
  }
}

export const api = {
  status: () => get('/plex/status'),
  ytmStatus: () => get('/ytm/status'),
  ytmConnect: (headers) => post('/ytm/connect', { headers }),
  ytmDisconnect: () => call('DELETE', '/ytm/connect'),
  ytmDiscover: () => get('/ytm/discover'),
  ytmNew: () => get('/ytm/new'),
  ytmNewRefresh: () => post('/ytm/new/refresh'),
  ytmDismiss: (browse_id) => post('/ytm/new/dismiss', { browse_id }),
  ytmNewHome: () => get('/ytm/new/home'),
  homeLayout: () => get('/settings/home'),
  setHomeLayout: (order, hidden) => call('PUT', '/settings/home', { order, hidden }),
  resetHomeLayout: () => call('DELETE', '/settings/home'),
  ytmHomeShelves: () => get('/ytm/home-shelves'),
  ytmWatch: (name) => get(`/ytm/watch${name !== undefined ? '?name=' + enc(name) : ''}`),
  ytmSetWatch: (name, watch) => call('PUT', '/ytm/watch', { name, watch }),
  ytmDownload: (item) => post('/ytm/download', item),
  ytmHistory: () => get('/ytm/history'),
  ytmJobs: () => get('/ytm/jobs'),
  explicitKnown: () => get('/explicit/known'),
  explicitMark: (track_id, explicit = true) => post('/explicit/mark', { track_id, explicit }),
  explicitScan: (force) => post('/explicit/scan' + (force ? '?force=true' : '')),
  explicitPlan: (album) => post('/explicit/plan' + (album ? '?album_id=' + enc(album) : '')),
  explicitStatus: () => get('/explicit/plan'),
  explicitApply: (track_ids) => post('/explicit/apply', { track_ids }),
  pullPrepare: (name, id) => post('/ytm/pull/prepare', { name, id: id || null }),
  pullStatus: () => get('/ytm/pull'),
  pullGo: (albums) => post('/ytm/pull/go', { albums }),
  compare: (id) => get(`/compare/${enc(id)}`),
  compareCheck: (id, name, browse_id) => post(`/compare/${enc(id)}/check`, { name, browse_id: browse_id || null }),
  compareDupes: (id, pick) => get(`/compare/${enc(id)}/dupes${pick ? `?pick=${enc(pick)}` : ''}`),
  compareNotDupes: (track_ids, undo) => post('/compare/not-dupes', { track_ids, undo: !!undo }),
  compareSearch: (q) => post('/compare/search', { q }),
  compareDownload: (id, key, browse_id, video_ids) => post(`/compare/${enc(id)}/download`, { key, browse_id, video_ids }),
  compareSettings: () => get('/compare/settings'),
  compareSettingsSave: (on, freq) => post('/compare/settings', { on, freq }),
  ytmDiagnose: () => get('/ytm/diagnose'),
  ytmOpen: (kind, id) => post('/ytm/open', { kind, id }),
  ytmTracks: (item) => post('/ytm/tracks', item),
  forgotten: (months = 6, length = 50) => post('/forgotten', { months, length }),
  plexHistory: () => get('/plexhistory'),
  importPlexHistory: () => post('/plexhistory/import', {}),
  clearPlexHistory: () => call('DELETE', '/plexhistory'),
  radio: (kind, id, length = 60, exclude = []) => post('/radio', { kind, id, length, exclude }),
  aiHint: (q) => get(`/ai/search/hint?q=${enc(q)}`),
  aiRadio: (text, length = 60) => post('/ai/radio', { text, length }),
  aiNext: (id, length = 40, exclude = []) => post(`/ai/radio/${enc(id)}/next`, { length, exclude }),
  aiUpdate: (id, body) => call('PATCH', `/ai/radio/${enc(id)}`, body),
  aiSaveRadio: (id, track_ids, title) => post(`/ai/radio/${enc(id)}/save`, { track_ids, title }),
  moods: () => get('/moods'),
  moodSongs: (mood) => get(`/moods/${enc(mood)}/songs`),
  trackMoods: (id) => get(`/moods/track/${enc(id)}`),
  setTrackMoods: (id, moods, energy) => call('PUT', `/moods/track/${enc(id)}`, { moods, energy }),
  moodsTagNow: (limit = 100) => post(`/moods/tag-now?limit=${limit}`),
  updateApply: () => post('/update/apply', {}),
  updateCheck: (fresh = false) => get('/update/check' + (fresh ? '?fresh=true' : '')),
  artists: () => cached('artists', 600000, () => allPages('/library/artists')),
  albums: () => cached('albums', 600000, () => allPages('/library/albums')),
  letters: (kind) => get(`/library/letters?kind=${kind}`),
  randomTracks: (n = 300) => get(`/library/random?limit=${n}`),
  tracksPage: (offset, limit = 200) => get(`/library/tracks?offset=${offset}&limit=${limit}`),
  playlists: () => cached('playlists', 120000, () => get('/library/playlists')),
  playlistTracks: (id) => get(`/library/playlists/${id}/tracks`),
  recentAlbums: () => cached('recent', 120000, () => get('/library/recent-albums')),
  credits: (id) => get(`/credits/artist/${id}`),
  artistAlbums: (id) => get(`/library/artists/${id}/albums`),
  artistShuffle: (id) => get(`/library/artists/${id}/shuffle`), // all their songs incl. features, random order
  albumTracks: (id) => get(`/library/albums/${id}/tracks`),
  search: (q) => get(`/library/search?q=${enc(q)}`),
  track: (id) => get(`/track/${id}`),
  waveform: (id, points = 200) => cached(`wave${id}:${points}`, 3600000, async () => (await get(`/waveform/${id}?points=${points}`)).points),
  ranks: (ids) => post('/rank/batch', { ids }),
  bulkPreview: (b) => post('/edit/bulk/preview', b),
  bulkApply: (b) => post('/edit/bulk/apply', b),
  groupRanks: (kind, ids) => post('/rank/groups', { kind, ids }),
  feedback: (id, like, never) => call('PUT', `/feedback/${id}`, { really_like: like, never_play: never }),
  logSeek: (e) => fetch('/events/seek', { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', 'X-API-Key': getKey() }, body: JSON.stringify(e) }).catch(() => {}),
  logPlay: (e, keepalive) => fetch('/events/play', { method: 'POST', keepalive: !!keepalive,
    headers: { 'X-API-Key': getKey(), 'Content-Type': 'application/json' }, body: JSON.stringify(e) }),
  releaseRules: () => get('/settings/releases'),
  setReleaseRules: (r) => call('PUT', '/settings/releases', r),
  emojis: () => get('/settings/emojis'),
  setEmojis: (e) => call('PUT', '/settings/emojis', e),
  resetEmojis: () => call('DELETE', '/settings/emojis'),
  // Daily Mix
  aiPlaylistStart: (prompt, length, variety, save = true) => post('/playlists/ai', { prompt, length, variety, save }),
  aiPlaylistSave: () => post('/playlists/ai/save'),
  aiPlaylistCancel: () => post('/playlists/ai/cancel'),
  aiPlaylistStatus: () => get('/playlists/ai/status'),
  dayPlaylists: () => get('/playlists/day'),
  saveDayPlaylist: (title, tracks) => post('/playlists/day', { title, tracks }),
  mixLatest: () => get('/mix/latest'),
  mixSettings: () => get('/mix/settings'),
  setMixSettings: (s) => call('PUT', '/mix/settings', s),
  mixActivity: () => get('/mix/activity'),
  testMixModel: (s) => post('/mix/settings/test', s),
  mixModels: (s) => post('/mix/settings/models', s),
  mixGenerate: () => post('/mix/generate'),
  // flags
  setFlag: (id, flag) => call('PUT', `/flags/${id}`, { flag }),
  clearFlag: (id) => call('DELETE', `/flags/${id}`),
  flags: () => get('/flags'),
  flagsDetail: () => get('/flags/detail'),
  // library maintenance
  refreshLibrary: async () => { await post('/cache/clear'); clearCache(); },
  rescan: () => post('/plex/rescan'),
  deleteFiles: (ids) => post('/files/delete', { track_ids: ids, confirm: true }),
  trash: () => get('/files/trash'),
  creditOverride: (kind, item_id, artist_id, action) => post('/credits/override', { kind, item_id, artist_id, action }),
  purgeOld: () => post('/rename/purge_old'),
  leftovers: () => get('/folders/leftovers'),
  removeLeftovers: (paths) => post('/folders/leftovers/remove', { paths, confirm: true }),
  restore: (id) => post(`/files/restore/${id}`),
  emptyTrash: () => post('/files/trash/empty', { track_ids: [], confirm: true }),
  // tags and cover art
  trackTags: (id) => get(`/tags/track/${id}`),
  suspicious: () => get('/cleanup/suspicious-artists'),
  keepList: () => get('/cleanup/keep'),
  keepArtist: (name) => post('/cleanup/keep', { name }),
  unkeepArtist: (name) => call('DELETE', `/cleanup/keep/${enc(name)}`),
  // merge artists
  mergeSuggestions: () => get('/merge/suggestions'),
  mergeDismiss: (a, b, undo) => post('/merge/dismiss', { a, b, undo: !!undo }),
  mergeHints: () => post('/merge/hints'),
  mergeHintsStatus: () => get('/merge/hints'),
  mergePreview: (main_id, artist_ids) => post('/merge/preview', { main_id, artist_ids }),
  mergeApply: (b) => post('/merge/apply', b),
  mergeStatus: (id) => get(`/merge/${enc(id)}`),
  mergeLog: () => get('/merge/log'),
  mergeUndo: (id, batch) => post(`/merge/undo/${enc(id)}${batch != null ? `?batch=${batch}` : ''}`),
  artistSuggest: (id) => get(`/cleanup/artist/${id}/suggest`),
  artistAiStart: (id) => post(`/cleanup/artist/${id}/ai`),
  artistAiStatus: (id) => get(`/cleanup/artist/${id}/ai`),
  applyTags: (changes, confirm) => post('/tags/apply', { changes, confirm_backup: confirm }),
  editPreview: (c) => post('/edit/preview', c),
  editApply: (c) => post('/edit/apply', { ...c, confirm_backup: true }),
  editUndo: (tag, ren) => post(`/edit/undo?${tag ? 'tag_batch=' + tag : ''}${tag && ren ? '&' : ''}${ren ? 'rename_batch=' + ren : ''}`),
  tagLog: () => get('/tags/log'),
  undoTags: (batch) => post(`/tags/undo/${batch}`),
  uploadArt: (id, blob, scope, confirm) => call('POST', `/tags/art/${id}?scope=${scope}&confirm_backup=${confirm}`, undefined, { body: blob, type: 'image/jpeg' }),
  artLog: () => get('/tags/art-log'),
  undoArt: (batch) => post(`/tags/art/undo/${batch}`),
  // checks
  checkProgress: () => get('/checks/progress'),
  checkStatus: () => get('/checks/status'),
  checkStart: () => post('/checks/start'),
  checkCancel: () => post('/checks/cancel'),
  checkList: (kind, q = '') => get(`/checks/${kind}${q}`),
  checkSafeDupes: () => get('/checks/duplicates/safe'),
  dupAiStart: () => post('/checks/duplicates/ai'),
  dupAiStatus: () => get('/checks/duplicates/ai'),
  dupAiStop: () => post('/checks/duplicates/ai/stop'),
  cleanDetectStatus: () => get('/checks/clean-detect'),
  cleanDetectRedo: () => post('/checks/clean-detect'),
  checkIgnore: (kind, key) => post('/checks/ignore', { kind, key }),
  // renaming
  renamePreview: (scope, id) => post('/rename/preview', { scope, id, confirm_backup: false }),
  renameApply: (scope, id, confirm) => post('/rename/apply', { scope, id, confirm_backup: confirm }),
  renameLog: () => get('/rename/log'),
  renameUndo: (batch) => post(`/rename/undo/${batch}`),
  // trim
  audioAnalyze: (id) => get(`/audio/${id}/analyze`),
  audioPeaks: (id, start, end, n) => get(`/audio/${id}/peaks?start=${start}&end=${end}&n=${n}`),
  audioSnap: async (id, t, window) => (await get(`/audio/${id}/snap?t=${t}&window=${window}`)).t,
  audioEdit: (id, keep, confirm) => post(`/audio/${id}/edit`, { keep, confirm_backup: confirm }),
  audioSplit: (id, parts, confirm) => post(`/audio/${id}/split`, { parts, confirm_backup: confirm }),
  audioSplitUndo: (id) => post(`/audio/split/undo/${id}`),
  audioEdits: () => get('/audio/edits'),
  audioUndo: (id) => post(`/audio/undo/${id}`),
};
