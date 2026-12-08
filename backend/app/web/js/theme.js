// Colour and background, picked separately in Settings > Appearance and remembered in this browser.
// One colour is a two-colour gradient that drives the icons, buttons, waveform and highlights.
export const SWATCHES = [ // name, start, end
  ['Teal', '#4dffb0', '#4a6cff'], ['Violet', '#e79bff', '#5570ff'], ['Coral', '#ffb852', '#ff3d9e'],
  ['Amber', '#ffec3d', '#ff6a2b'], ['Sky', '#58f7ff', '#6f63ff'], ['Lime', '#eeff38', '#00cfa6'],
  ['Rose', '#ff7fb5', '#8a62ff'], ['Silver', '#ffffff', '#6b7da3'],
];
export const BACKGROUNDS = [ // name, top, bottom
  ['Classic', '#0e1015', '#0e1015'], ['Teal', '#134540', '#0c1426'], ['Violet', '#34215f', '#0f1022'],
  ['Coral', '#512229', '#1a0f1c'], ['Amber', '#47340c', '#180f0b'], ['Sky', '#103d61', '#0b1028'],
  ['Lime', '#304510', '#08201a'], ['Rose', '#4e1d4b', '#140f2a'], ['Silver', '#393f4e', '#101217'],
];
// the solid colours picked before the gradients existed
const OLD = { '#3dd6c4': 'Teal', '#a78bfa': 'Violet', '#ff7a6b': 'Coral', '#f5a524': 'Amber', '#4fb3ff': 'Sky', '#a3e635': 'Lime' };
const KEY = 'pmp_accent', BG_KEY = 'pmp_bg';
const read = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
const hex = (r, g, b) => '#' + [r, g, b].map((v) => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, '0')).join('');
const rgb = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));

function toHsl([r, g, b]) {
  r /= 255; g /= 255; b /= 255;
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), l = (mx + mn) / 2, d = mx - mn;
  let h = 0, s = 0;
  if (d) {
    s = d / (1 - Math.abs(2 * l - 1));
    h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
    h *= 60; if (h < 0) h += 360;
  }
  return [h, s, l];
}
function fromHsl(h, s, l) {
  const c = (1 - Math.abs(2 * l - 1)) * s, x = c * (1 - Math.abs(((h / 60) % 2) - 1)), m = l - c / 2;
  const [r, g, b] = h < 60 ? [c, x, 0] : h < 120 ? [x, c, 0] : h < 180 ? [0, c, x] : h < 240 ? [0, x, c] : h < 300 ? [x, 0, c] : [c, 0, x];
  return hex((r + m) * 255, (g + m) * 255, (b + m) * 255);
}

export function getAccent() {
  const saved = (read(KEY) || '').toLowerCase();
  const old = SWATCHES.find(([n]) => n === OLD[saved]);
  return old ? old[1] : saved || SWATCHES[0][1];
}
export function getBackground() { return BACKGROUNDS.find(([n]) => n === read(BG_KEY)) || BACKGROUNDS[0]; }

export function applyAccent(color = getAccent()) {
  const preset = SWATCHES.find(([, a]) => a === color);
  let second = preset && preset[2];
  if (!second) { // a custom colour: the same colour turned toward blue and a little deeper
    const [h, s, l] = toHsl(rgb(color));
    second = fromHsl((h + 60) % 360, Math.min(1, s), Math.max(0.35, Math.min(0.62, l - 0.08)));
  }
  const [r, g, b] = rgb(color);
  const dark = (0.299 * r + 0.587 * g + 0.114 * b) > 150;
  const st = document.documentElement.style;
  st.setProperty('--accent', color);
  st.setProperty('--accent2', second);
  st.setProperty('--accent-ink', dark ? '#0b1214' : '#ffffff');
  st.setProperty('--grad', `linear-gradient(145deg, ${color}, ${second})`);
  dispatchEvent(new Event('themechange'));
}

export function applyBackground() {
  const [name, top, bottom] = getBackground();
  const st = document.documentElement.style;
  const props = ['--bg', '--bg-image', '--surface', '--surface2', '--line', '--chrome'];
  if (name === 'Classic') { for (const p of props) st.removeProperty(p); return; } // the values in style.css
  const base = `color-mix(in srgb, ${top} 35%, ${bottom})`;
  st.setProperty('--bg', bottom);
  st.setProperty('--bg-image', `linear-gradient(155deg, ${top}, ${bottom} 75%)`);
  st.setProperty('--surface', `color-mix(in srgb, #ffffff 5%, ${base})`);
  st.setProperty('--surface2', `color-mix(in srgb, #ffffff 10%, ${base})`);
  st.setProperty('--line', `color-mix(in srgb, #ffffff 16%, ${base})`);
  st.setProperty('--chrome', `color-mix(in srgb, #000000 30%, ${base})`);
}

export function setAccent(color) { try { localStorage.setItem(KEY, color); } catch (e) {} applyAccent(color); }
export function setBackground(name) { try { localStorage.setItem(BG_KEY, name); } catch (e) {} applyBackground(); dispatchEvent(new Event('themechange')); }
export function resetLook() { try { localStorage.removeItem(KEY); localStorage.removeItem(BG_KEY); } catch (e) {} applyBackground(); applyAccent(SWATCHES[0][1]); }
