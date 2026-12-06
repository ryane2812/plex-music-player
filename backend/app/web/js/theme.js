// The accent colour. One value drives the buttons, the icons, the waveform and the highlights,
// so the whole app keeps one look. It is remembered in this browser.
export const SWATCHES = [
  ['Teal', '#3dd6c4'], ['Violet', '#a78bfa'], ['Coral', '#ff7a6b'],
  ['Amber', '#f5a524'], ['Sky', '#4fb3ff'], ['Lime', '#a3e635'],
];
const KEY = 'pmp_accent';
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

export function getAccent() { try { return localStorage.getItem(KEY) || SWATCHES[0][1]; } catch (e) { return SWATCHES[0][1]; } }

export function applyAccent(color = getAccent()) {
  const [h, s, l] = toHsl(rgb(color));
  // the second colour of the gradient: the same colour turned toward blue and a little deeper
  const second = fromHsl((h + 38) % 360, Math.min(1, s * 0.95), Math.max(0.3, Math.min(0.55, l - 0.05)));
  const [r, g, b] = rgb(color);
  const dark = (0.299 * r + 0.587 * g + 0.114 * b) > 150;
  const st = document.documentElement.style;
  st.setProperty('--accent', color);
  st.setProperty('--accent2', second);
  st.setProperty('--accent-ink', dark ? '#0b1214' : '#ffffff');
  st.setProperty('--grad', `linear-gradient(180deg, ${color}, ${second})`);
  dispatchEvent(new Event('themechange'));
}

export function setAccent(color) { try { localStorage.setItem(KEY, color); } catch (e) {} applyAccent(color); }
export function resetAccent() { try { localStorage.removeItem(KEY); } catch (e) {} applyAccent(SWATCHES[0][1]); }
