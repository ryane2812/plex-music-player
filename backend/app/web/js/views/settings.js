import { api, clearKey } from '../api.js';
import { h, toast, guard, when } from '../ui.js';
import { SWATCHES, getAccent, setAccent, resetAccent } from '../theme.js';
import { icon } from '../icons.js';
import { updateNow } from '../updater.js';

const TIERS = [['loved', 'Loved (you pressed Really like)'], ['liked', 'Liked'], ['neutral', 'Neutral'], ['skipped', 'Skipped a lot'], ['avoid', 'Avoid (Never again)']];

export default async function () {
  const root = h('div', { class: 'stack', style: { maxWidth: '720px' } }, h('h2', null, 'Settings'));

  // Appearance: one accent colour drives every button, icon and highlight
  const look = h('div', { class: 'card stack' }, h('b', null, 'Appearance'), h('p', { class: 'muted small' }, 'Pick the accent colour. Buttons, icons, the waveform and highlights all follow it. Saved in this browser.'));
  const row = h('div', { class: 'row wrap' });
  const custom = h('input', { type: 'color', value: getAccent(), title: 'Any colour', style: { width: '44px', height: '34px', padding: '0', border: 'none', background: 'none' } });
  const paint = () => {
    const cur = getAccent().toLowerCase();
    row.replaceChildren(...SWATCHES.map(([name, c]) => h('button', {
      class: 'swatch' + (c === cur ? ' on' : ''), title: name, style: { background: c },
      onclick: () => { setAccent(c); custom.value = c; paint(); },
    })), custom, h('span', { class: 'row' }, icon('play', 34), icon('heart', 34), icon('shuffle', 34), icon('list', 34)));
  };
  custom.addEventListener('input', () => { setAccent(custom.value); paint(); });
  const resetL = h('button', { class: 'btn small' }, 'Reset');
  resetL.onclick = () => { resetAccent(); custom.value = getAccent(); paint(); };
  paint();
  look.append(row, h('div', { class: 'row' }, resetL));
  root.append(look);

  // Updates: always here, even when no bar is showing
  const upBox = h('div', { class: 'card stack' }, h('b', null, 'Updates'));
  const upMsg = h('p', { class: 'muted' }, 'Press the button to see if GitHub has a newer version than the one running.');
  const upBtn = h('button', { class: 'btn primary' }, 'Check for updates');
  const upNow = h('button', { class: 'btn primary', style: { display: 'none' } }, 'Update now');
  upNow.onclick = guard(upNow, () => updateNow((t) => { upMsg.textContent = t; }));
  upBtn.onclick = guard(upBtn, async () => {
    const r = await api.updateCheck(true);
    const built = r.built_at ? new Date(r.built_at * 1000).toLocaleString() : 'unknown';
    if (!r.reachable) upMsg.textContent = `This server was built ${built}. It could not reach GitHub to compare.`;
    else if (r.available) { upMsg.textContent = `Update available: ${r.latest.message} (${r.latest.sha}). Running build: ${built}. ` + (r.can_apply ? 'Press Update now.' : 'Press Redeploy in Dockge, then reload.'); upNow.style.display = r.can_apply ? '' : 'none'; }
    else upMsg.textContent = `Up to date. Running build: ${built}.`;
  });
  upBox.append(upMsg, h('div', { class: 'row' }, upBtn, upNow, h('button', { class: 'btn', onclick: () => location.reload() }, 'Reload this page')));
  root.append(upBox);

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

  // Daily Mix
  const mixBox = h('div', { class: 'card stack' }, h('b', null, 'Daily Mix'));
  try {
    const s = await api.mixSettings();
    const style = h('select', null, ['familiar', 'balanced', 'exploratory'].map((v) => h('option', { value: v, selected: v === s.style }, v)));
    const len = h('input', { type: 'number', min: 10, max: 200, value: s.length });
    const model = h('input', { type: 'text', value: s.model || '' });
    const save = h('button', { class: 'btn primary' }, 'Save');
    save.onclick = guard(save, async () => { await api.setMixSettings({ style: style.value, length: Number(len.value), model: model.value }); toast('Saved'); });
    mixBox.append(
      h('p', { class: s.endpoint_reachable ? 'ok small' : 'err small' }, s.endpoint ? `Model server ${s.endpoint}: ${s.endpoint_reachable ? 'reachable' : 'not reachable'}` : 'No model server set (LLM_BASE_URL)'),
      h('label', { class: 'field' }, h('span', null, 'Default style'), style),
      h('label', { class: 'field' }, h('span', null, 'Songs in the mix'), len),
      h('label', { class: 'field' }, h('span', null, 'Model name'), model), save);
  } catch (e) { mixBox.append(h('p', { class: 'err' }, e.message)); }
  root.append(mixBox);

  // emojis
  const emBox = h('div', { class: 'card stack' }, h('b', null, 'Ranking emojis'), h('p', { class: 'muted small' }, 'Shown next to songs here and in the phone app (and in Android Auto).'));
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
