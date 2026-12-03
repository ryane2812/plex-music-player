// Plays only some parts of a song (for the trim editor), on its own audio element so the main queue is untouched.
import { streamUrl } from './api.js';
import { pauseForPreview } from './player.js';

const a = new Audio();
a.preload = 'auto';
let ranges = [];
let at = 0;
let onEnd = () => {};

a.addEventListener('timeupdate', () => {
  if (!ranges.length) return;
  const [, end] = ranges[at];
  if (a.currentTime >= end - 0.02) {
    if (at + 1 < ranges.length) { at++; a.currentTime = ranges[at][0]; } else stopPreview();
  }
});
a.addEventListener('ended', () => stopPreview());

export function playRanges(trackId, list, done) {
  pauseForPreview();
  const src = streamUrl(trackId);
  ranges = list.filter(([s, e]) => e - s > 0.05);
  if (!ranges.length) return;
  at = 0;
  onEnd = done || (() => {});
  const start = () => { a.currentTime = ranges[0][0]; a.play().catch(() => {}); };
  if (!a.src.endsWith(src) && a.src !== src) { a.src = src; a.addEventListener('loadedmetadata', start, { once: true }); a.load(); }
  else start();
}
export function stopPreview() { a.pause(); ranges = []; const f = onEnd; onEnd = () => {}; f(); }
export const previewing = () => !a.paused;
export const previewTime = () => a.currentTime;
