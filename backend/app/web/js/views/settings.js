import { api, clearKey } from '../api.js';
import { h, toast, guard, when } from '../ui.js';
import { SWATCHES, BACKGROUNDS, getAccent, setAccent, getBackground, setBackground, resetLook } from '../theme.js';
import { icon } from '../icons.js';
import { updateNow } from '../updater.js';

const TIERS = [['loved', 'Loved (you pressed Really like)'], ['liked', 'Liked'], ['neutral', 'Neutral'], ['skipped', 'Skipped a lot'], ['avoid', 'Avoid (Never again)']];

export default async function () {
  const root = h('div', { class: 'stack' }, h('h2', null, 'Settings'));

  // Appearance: a colour and a background, picked separately
  const look = h('div', { class: 'card stack' }, h('b', null, 'Appearance'), h('p', { class: 'muted small' }, 'Pick a colour and a background. Any two can be mixed. Saved in this browser.'));
  const row = h('div', { class: 'row wrap' }), grounds = h('div', { class: 'row wrap' });
  const custom = h('input', { type: 'color', value: getAccent(), title: 'Any colour', style: { width: '44px', height: '34px', padding: '0', border: 'none', background: 'none' } });
  const swatch = (name, from, to, on, pick) => h('button', {
    class: 'swatch' + (on ? ' on' : ''), title: name, 'aria-label': name, 'aria-pressed': String(on),
    style: { background: `linear-gradient(145deg, ${from}, ${to})` }, onclick: pick });
  const paint = () => {
    const cur = getAccent().toLowerCase(), bg = getBackground()[0];
    row.replaceChildren(h('span', { style: { width: '90px' } }, 'Colour'), ...SWATCHES.map(([name, a, b]) => swatch(name, a, b, a === cur, () => { setAccent(a); custom.value = a; paint(); })), custom);
    grounds.replaceChildren(h('span', { style: { width: '90px' } }, 'Background'), ...BACKGROUNDS.map(([name, a, b]) => swatch(name, a, b, name === bg, () => { setBackground(name); paint(); })));
  };
  custom.addEventListener('input', () => { setAccent(custom.value); paint(); });
  const resetL = h('button', { class: 'btn small' }, 'Reset');
  resetL.onclick = () => { resetLook(); custom.value = getAccent(); paint(); };
  paint();
  look.append(row, grounds, h('div', { class: 'row' }, icon('play', 34), icon('heart', 34, true), icon('shuffle', 34), icon('radio', 34), resetL));
  root.append(look);

  // Updates: always here, even when no bar is showing
  const upBox = h('div', { class: 'card stack' }, h('b', null, 'Updates'));
  const upMsg = h('p', { class: 'muted' }, 'Press the button to see if GitHub has a newer version than the one running.');
  const upBtn = h('button', { class: 'btn primary' }, 'Check for updates');
  const upNow = h('button', { class: 'btn primary', style: { display: 'none' } }, 'Update now');
  upNow.onclick = guard(upNow, () => updateNow((t) => { upMsg.textContent = t; }));
  upBtn.onclick = guard(upBtn, async () => {
    const r = await api.updateCheck(true);
    const v = r.version && r.version.version && r.version.version !== 'dev' ? r.version.version : '';
    const running = v ? `version ${v}` : 'an unknown version';
    if (!r.reachable) upMsg.textContent = `This server is running ${running}. It could not reach GitHub to compare.`;
    else if (r.available) { const nv = r.latest.version ? `version ${r.latest.version}` : r.latest.message; upMsg.textContent = `Update available: ${nv} (${r.latest.sha}). Running ${running}. ` + (r.can_apply ? 'Press Update now.' : 'Press Redeploy in Dockge, then reload.'); upNow.style.display = r.can_apply ? '' : 'none'; }
    else upMsg.textContent = `Up to date. Running ${running}.`;
  });
  upBox.append(upMsg, h('div', { class: 'row' }, upBtn, upNow, h('button', { class: 'btn', onclick: () => location.reload() }, 'Reload this page')));
  root.append(upBox);

  // YouTube Music: sign in once by pasting the headers of a request to music.youtube.com
  const ytBox = h('div', { class: 'card stack' }, h('b', null, 'YouTube Music'), h('p', { class: 'muted' }, 'Checking…'));
  // Compare to YouTube Music: check the most-played artists early in the morning, so the artist page opens instantly
  const preBox = h('div', { class: 'stack', style: { borderTop: '1px solid var(--line)', paddingTop: '12px' } });
  const drawPre = async () => {
    let c;
    try { c = await api.compareSettings(); } catch (e) { preBox.replaceChildren(h('p', { class: 'err small' }, e.message)); return; }
    const on = h('input', { type: 'checkbox', checked: c.on });
    const freq = (v, label) => h('button', { class: 'btn small' + (c.freq === v ? ' sel' : ''), role: 'radio', 'aria-checked': String(c.freq === v),
      onclick: async () => { try { await api.compareSettingsSave(on.checked, v); drawPre(); } catch (e) { toast(e.message, 'error'); } } }, label);
    on.onchange = async () => { try { await api.compareSettingsSave(on.checked, c.freq); drawPre(); } catch (e) { toast(e.message, 'error'); } };
    const st = c.status || {};
    const last = st.running ? `Running now: ${st.done} of ${st.total} artists` : c.last_run ? `Last run: ${when(c.last_run)}` : 'Not run yet';
    preBox.replaceChildren(
      h('label', { class: 'row', style: { alignItems: 'flex-start' } }, on, h('span', { class: 'stack', style: { gap: '2px' } },
        h('b', null, 'Pre-check artists for Compare'),
        h('span', { class: 'muted small' }, `Checks your ${c.artists} most-played artists against YouTube Music from 4 AM, so Compare to YouTube Music on their artist page opens straight away. With this off, Compare checks live when you open it.`))),
      h('div', { class: 'row', role: 'radiogroup', 'aria-label': 'How often', style: { paddingLeft: '28px', opacity: c.on ? 1 : 0.5 } },
        h('span', { class: 'muted small' }, 'How often'), freq('nightly', 'Nightly'), freq('weekly', 'Weekly')),
      h('span', { class: 'muted small', style: { paddingLeft: '28px' } }, last + (st.error ? ` · last problem: ${st.error}` : '')));
  };
  // New releases: every library artist is checked nightly; these are the ones turned off
  const watchBox = h('div', { class: 'stack', style: { borderTop: '1px solid var(--line)', paddingTop: '12px' } });
  const drawWatch = async () => {
    let r;
    try { r = await api.ytmWatch(); } catch (e) { watchBox.replaceChildren(h('p', { class: 'err small' }, e.message)); return; }
    watchBox.replaceChildren(h('b', null, 'New releases'),
      h('span', { class: 'muted small' }, 'Every artist in your library is checked on YouTube Music each night at about 1 AM. New releases show on Home and on Discover. ' +
        (r.off.length ? 'These artists are turned off:' : 'No artists are turned off. Use "Stop watching" on a release, or the switch on an artist page.')),
      ...r.off.map((a) => h('div', { class: 'row' }, h('span', { class: 'grow ellipsis' }, a.name),
        h('button', { class: 'btn small', onclick: async () => { try { await api.ytmSetWatch(a.name, true); toast(`Watching ${a.name} again`); drawWatch(); } catch (e) { toast(e.message, 'error'); } } }, 'Watch again'))));
  };
  const drawYt = async () => {
    let s;
    try { s = await api.ytmStatus(); } catch (e) { ytBox.replaceChildren(h('b', null, 'YouTube Music'), h('p', { class: 'err' }, e.message)); return; }
    if (s.connected) {
      const off = h('button', { class: 'btn' }, 'Disconnect');
      off.onclick = guard(off, async () => { await api.ytmDisconnect(); drawYt(); });
      ytBox.replaceChildren(h('b', null, 'YouTube Music'), h('p', { class: 'ok' }, 'Connected.'),
        h('p', { class: 'muted small' }, `Downloads go to ${s.folder} as ${s.format.toUpperCase()}. ${s.archive_known} songs from your earlier downloads are known, so they are never fetched again.`),
        h('div', { class: 'row' }, h('a', { class: 'btn primary', href: '#/discover' }, 'Open Discover'), off), watchBox, preBox);
      drawWatch();
      drawPre();
      return;
    }
    const box = h('textarea', { rows: 6, placeholder: 'Paste the request headers here', style: { width: '100%', fontFamily: 'monospace', fontSize: '12px' } });
    const go = h('button', { class: 'btn primary' }, 'Connect');
    const msg = h('p', { class: 'small' });
    go.onclick = guard(go, async () => {
      msg.textContent = ''; msg.className = 'small';
      try { const r = await api.ytmConnect(box.value); if (r.signed_in === false) { toast('Saved, but YouTube treats it as signed out', 'error'); msg.className = 'small err'; msg.textContent = 'YouTube is not treating these headers as signed in, so your feed will be generic. Copy them again from a private window (see the tip below) and paste them here.'; return; } toast('Connected to YouTube Music.'); drawYt(); } catch (e) { msg.className = 'small err'; msg.textContent = e.message; }
    });
    ytBox.replaceChildren(h('b', null, 'YouTube Music'),
      h('ol', { class: 'muted small', style: { margin: '0', paddingLeft: '18px' } },
        h('li', null, 'Open a PRIVATE / incognito window, go to music.youtube.com and sign in. (A normal window refreshes its login every few minutes, which makes copied headers stop working.)'),
        h('li', null, 'Press F12, open the Network tab, type "browse" in the filter, and click any song or the Home button so a "browse" request appears.'),
        h('li', null, 'Right-click that request, Copy, then Copy as cURL (or copy its Request Headers). Paste it below, then close the private window without signing out.')),
      box, h('div', { class: 'row' }, go), msg,
      h('p', { class: 'muted small' }, 'The login is stored only on your server. It lasts until you sign out of Google or change your password.'));
  };
  drawYt();
  root.append(ytBox);

  // Plex
  const plexBox = h('div', { class: 'card' }, h('b', null, 'Plex'), h('p', { class: 'muted' }, 'Checking…'));
  api.status().then((s) => plexBox.replaceChildren(h('b', null, 'Plex'), h('p', null, `${s.server} · ${s.library}`),
    h('p', { class: 'muted' }, `${s.artists} artists · ${s.albums} albums · ${s.tracks} songs`)))
    .catch((e) => plexBox.replaceChildren(h('b', null, 'Plex'), h('p', { class: 'err' }, 'Could not reach Plex: ' + e.message)));
  const refresh = h('button', { class: 'btn' }, 'Refresh library lists');
  refresh.onclick = guard(refresh, async () => { await api.refreshLibrary(); toast('Lists will reload from Plex.'); });
  const rescan = h('button', { class: 'btn' }, 'Ask Plex to rescan');
  rescan.onclick = guard(rescan, async () => { await api.rescan(); toast('Plex is rescanning.'); });
  plexBox.append(h('div', { class: 'row' }, refresh, rescan));
  root.append(plexBox);

  // AI model: where the Daily Mix and AI playlists get their answers. Saved here, it overrides Dockge's .env defaults.
  const aiBox = h('div', { class: 'card stack' }, h('b', null, 'AI model'), h('p', { class: 'muted' }, 'Checking…'));
  const PRESETS = [['Ollama', 11434], ['LM Studio', 1234], ['Hermes Agent', 8642]];
  const drawAi = async (keep) => {
    let s;
    try { s = await api.mixSettings(); } catch (e) { aiBox.replaceChildren(h('b', null, 'AI model'), h('p', { class: 'err' }, e.message)); return; }
    const addr = h('input', { type: 'text', value: keep?.addr ?? s.base_url ?? '', placeholder: 'http://192.168.1.50:11434/v1', autocomplete: 'off', spellcheck: 'false' });
    const model = h('input', { type: 'text', value: keep?.model ?? s.model ?? '', autocomplete: 'off', spellcheck: 'false' });
    // dropdown of the models the server says are installed; filled on load and again after every test
    const pick = h('select', { style: { display: 'none', marginTop: '6px' } });
    const fillModels = (ids) => {
      pick.replaceChildren(h('option', { value: '' }, `Installed models (${ids.length}), pick one…`), ids.map((m) => h('option', { value: m, selected: m === model.value.trim() }, m)));
      pick.style.display = ids.length ? '' : 'none';
    };
    pick.onchange = () => { if (pick.value) model.value = pick.value; };
    fillModels(s.models || []);
    const key = h('input', { type: 'password', value: '', autocomplete: 'new-password', placeholder: s.key_set ? 'Key is set. Type a new one to replace it.' : 'No key (Ollama and LM Studio do not need one)' });
    const out = h('div', { class: 'stack' });
    const typed = () => ({ base_url: addr.value.trim(), model: model.value.trim(), ...(key.value ? { api_key: key.value } : {}) });
    const preset = (port) => {
      let host = '';
      try { host = new URL(addr.value.trim()).hostname; } catch { /* nothing typed yet */ }
      addr.value = `http://${host || 'HOST'}:${port}/v1`;
      if (!host) { addr.focus(); addr.setSelectionRange(7, 11); }
    };
    const show = (r) => {
      const lines = [];
      if (r.error) lines.push(h('p', { class: 'err small' }, r.error));
      if (r.models?.length) fillModels(r.models);
      else if (r.reachable) lines.push(h('p', { class: 'muted small' }, 'This server did not list its models. Type the model name.'));
      if (r.reachable) lines.push(h('p', { class: 'ok small' }, `Server reachable${r.models?.length ? `, ${r.models.length} model${r.models.length === 1 ? '' : 's'} listed` : ''}.`));
      if (r.reachable && r.model_found === true) lines.push(h('p', { class: 'ok small' }, `Model "${r.model}" found.`));
      if (r.json_ok) lines.push(h('p', { class: 'ok small' }, `Test request returned valid JSON (${r.seconds}s).`));
      out.replaceChildren(...lines);
    };
    const test = h('button', { class: 'btn' }, 'Test connection');
    test.onclick = guard(test, async () => { out.replaceChildren(h('p', { class: 'muted small' }, 'Testing… a model that is not loaded yet can take a minute.')); show(await api.testMixModel(typed())); });
    const getModels = h('button', { class: 'btn' }, 'Get models');
    getModels.onclick = guard(getModels, async () => {
      out.replaceChildren(h('p', { class: 'muted small' }, 'Asking the server…'));
      const r = await api.mixModels({ base_url: addr.value.trim(), ...(key.value ? { api_key: key.value } : {}) });
      if (r.error && !r.models?.length) { out.replaceChildren(h('p', { class: 'err small' }, 'Could not get models: ' + r.error)); return; }
      fillModels(r.models);
      const cur = model.value.trim();
      out.replaceChildren(h('p', { class: 'ok small' }, `Found ${r.models.length} model${r.models.length === 1 ? '' : 's'}.`),
        ...(cur && !r.models.includes(cur) ? [h('p', { class: 'err small' }, `Your current model name "${cur}" is not one of them. Pick one from the list.`)] : []));
    });
    const doSave = async (extra) => {
      await api.setMixSettings({ ...typed(), ...extra });
      toast('Saved. The next mix uses these settings.');
      await drawAi();
    };
    const save = h('button', { class: 'btn primary' }, 'Save');
    save.onclick = guard(save, async () => {
      out.replaceChildren(h('p', { class: 'muted small' }, 'Testing before saving…'));
      const r = await api.testMixModel(typed());
      if (!r.error) { await doSave(); return; }
      show(r);
      const anyway = h('button', { class: 'btn' }, 'Save anyway');
      anyway.onclick = guard(anyway, () => doSave());
      out.append(h('p', { class: 'small' }, 'The test failed, so nothing was saved and the previous settings are still in use.'), h('div', { class: 'row' }, anyway));
    });
    const resetBtns = [];
    const resetOne = (field, label, saved, def) => {
      if (saved !== 'app') return;
      const b = h('button', { class: 'btn small' }, label);
      b.onclick = guard(b, async () => { await api.setMixSettings({ reset: [field] }); toast('Back to the default from Dockge.'); await drawAi(); });
      resetBtns.push(b);
    };
    resetOne('base_url', 'Address: use Dockge default', s.base_url_source);
    resetOne('model', 'Model: use Dockge default', s.model_source);
    resetOne('api_key', 'Key: use Dockge default', s.key_source);
    if (s.key_set) {
      const rm = h('button', { class: 'btn small' }, 'Remove key');
      rm.onclick = guard(rm, async () => { await api.setMixSettings({ api_key: '' }); toast('Key removed.'); await drawAi(); });
      resetBtns.push(rm);
    }
    const src = (x) => (x === 'app' ? 'saved here' : 'from Dockge');
    aiBox.replaceChildren(h('b', null, 'AI model'),
      h('p', { class: s.endpoint_reachable ? 'ok small' : 'err small' }, s.endpoint ? `Model server ${s.endpoint}: ${s.endpoint_reachable ? 'reachable' : 'not reachable'}` : 'No model server set yet.'),
      h('p', { class: 'muted small' }, 'Any OpenAI-compatible server works. Changes apply to the next mix, no restart needed. Values saved here override the ones in Dockge\'s .env.'),
      h('div', { class: 'row wrap' }, h('span', { class: 'muted small' }, 'Fill in the usual address for:'), PRESETS.map(([n, p]) => h('button', { class: 'btn small', onclick: () => preset(p) }, n))),
      h('label', { class: 'field' }, h('span', null, `Server address (${src(s.base_url_source)})`), addr),
      h('label', { class: 'field' }, h('span', null, `Model name (${src(s.model_source)}). Press Get models to list what the server has installed.`), model, pick),
      h('label', { class: 'field' }, h('span', null, `API key (${s.key_set ? src(s.key_source) : 'none'}). Never shown again after saving.`), key),
      h('div', { class: 'row wrap' }, getModels, test, save), out,
      resetBtns.length ? h('div', { class: 'row wrap' }, resetBtns) : null);
  };
  await drawAi();
  root.append(aiBox);

  // Daily Mix
  const mixBox = h('div', { class: 'card stack' }, h('b', null, 'Daily Mix'));
  try {
    const s = await api.mixSettings();
    const style = h('select', null, ['familiar', 'balanced', 'exploratory'].map((v) => h('option', { value: v, selected: v === s.style }, v)));
    const len = h('input', { type: 'number', min: 10, max: 200, value: s.length });
    const save = h('button', { class: 'btn primary' }, 'Save');
    save.onclick = guard(save, async () => { await api.setMixSettings({ style: style.value, length: Number(len.value) }); toast('Saved'); });
    mixBox.append(
      h('label', { class: 'field' }, h('span', null, 'Default style'), style),
      h('label', { class: 'field' }, h('span', null, 'Songs in the mix'), len), save);
  } catch (e) { mixBox.append(h('p', { class: 'err' }, e.message)); }
  root.append(mixBox);

  // Plex history: a one-off import of old play counts and stars
  const phBox = h('div', { class: 'card stack' }, h('b', null, 'Plex history'),
    h('p', { class: 'muted small' }, 'Gives Prex a head start from your old Plex listening. Every 20 Plex plays count as 1 play here, and songs rated 4 stars or more start as Liked. Your plays, likes and skips in Prex take over from there. Shuffle library is not affected.'));
  const phMsg = h('p', { class: 'muted' }, 'Checking…');
  const phRun = h('button', { class: 'btn primary' }, 'Import from Plex');
  const phClear = h('button', { class: 'btn', style: { display: 'none' } }, 'Remove imported data');
  const showPh = (s) => {
    phMsg.textContent = s.imported_at ? `Imported ${new Date(s.imported_at).toLocaleString()}: ${s.songs} songs (${s.played} with plays, ${s.starred} rated 4 stars or more).` : 'Nothing imported yet.';
    phRun.textContent = s.imported_at ? 'Import again' : 'Import from Plex';
    phClear.style.display = s.imported_at ? '' : 'none';
  };
  phRun.onclick = guard(phRun, async () => {
    phMsg.textContent = 'Reading your Plex library. This can take a minute…';
    try { showPh(await api.importPlexHistory()); toast('Plex history imported'); } catch (e) { phMsg.textContent = `Import failed, nothing was changed: ${e.message}`; }
  });
  phClear.onclick = guard(phClear, async () => { showPh(await api.clearPlexHistory()); toast('Removed'); });
  api.plexHistory().then(showPh).catch((e) => { phMsg.textContent = e.message; });
  phBox.append(phMsg, h('div', { class: 'row' }, phRun, phClear));
  root.append(phBox);

  // Artist page: where singles end and albums begin. Shared with the phone app.
  const relBox = h('div', { class: 'card stack' }, h('b', null, 'Artist page'), h('p', { class: 'muted' }, 'Checking…'));
  api.releaseRules().then((r) => {
    const num = (value) => h('input', { type: 'number', min: '0', max: '30', value: String(value), style: { width: '80px' } });
    const single = num(r.single_max), ep = num(r.ep_max), title = h('input', { type: 'checkbox', checked: r.ep_title });
    const save = h('button', { class: 'btn primary' }, 'Save');
    save.onclick = guard(save, async () => {
      if (single.value === '' || ep.value === '') { toast('Fill in both numbers.', 'error'); return; }
      const got = await api.setReleaseRules({ single_max: Number(single.value), ep_max: Number(ep.value), ep_title: title.checked });
      single.value = got.single_max; ep.value = got.ep_max; toast('Saved.');
    });
    relBox.replaceChildren(h('b', null, 'Artist page'),
      h('p', { class: 'muted small' }, 'Counts the songs you have. Anything bigger than an EP is an album.'),
      h('label', { class: 'row' }, h('span', { style: { width: '220px' } }, 'A single has at most this many songs'), single),
      h('label', { class: 'row' }, h('span', { style: { width: '220px' } }, 'An EP has at most this many songs'), ep),
      h('label', { class: 'row' }, title, h('span', null, 'Always treat a title with "EP" in it as an EP')),
      h('div', { class: 'row' }, save));
  }).catch((e) => relBox.replaceChildren(h('b', null, 'Artist page'), h('p', { class: 'err' }, e.message)));
  root.append(relBox);

  // emojis
  const emBox = h('div', { class: 'card stack' }, h('b', null, 'Ranking emojis for Android Auto'), h('p', { class: 'muted small' }, 'The car can only show text, so it uses these. The web and phone apps show the Prex icons.'));
  const em = await api.emojis();
  const inputs = {};
  for (const [k, label] of TIERS) { inputs[k] = h('input', { type: 'text', value: em[k], style: { width: '80px' } }); emBox.append(h('label', { class: 'row' }, h('span', { class: 'grow' }, label), inputs[k])); }
  const saveE = h('button', { class: 'btn primary' }, 'Save emojis');
  saveE.onclick = guard(saveE, async () => { await api.setEmojis(Object.fromEntries(TIERS.map(([k]) => [k, inputs[k].value]))); toast('Saved'); });
  const resetE = h('button', { class: 'btn' }, 'Reset to defaults');
  resetE.onclick = guard(resetE, async () => { const d = await api.resetEmojis(); for (const [k] of TIERS) inputs[k].value = d[k]; toast('Reset'); });
  emBox.append(h('div', { class: 'row' }, saveE, resetE));
  root.append(emBox);

  const out = h('button', { class: 'btn danger' }, 'Forget the API key on this computer');
  out.onclick = () => { clearKey(); location.reload(); };
  root.append(out);
  return root;
}
