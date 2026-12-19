import { h } from '../ui.js';

const CARDS = [
  ['#/cleanup/artists', 'Messy artists', 'Artists that look like bad tags (numbers, one song, "feat." names). Fix the tags, keep them, or merge artists into one.'],
  ['#/checks', 'Checks', 'Find duplicates, files that will not play and songs with missing tags.'],
  ['#/flags', 'Flagged songs', 'Songs you marked: needs explicit version, remove, broken file.'],
  ['#/rename', 'Rename files', 'Rename files and folders to Artist/Album/01 - Title from the tags. Do this last.'],
  ['#/leftovers', 'Leftover folders', 'Folders with no songs left in them, like what a move leaves behind.'],
  ['#/trash', 'Trash', 'Files you deleted. Restore them or erase them for good.'],
  ['#/changes', 'Changes and undo', 'Every tag, cover, trim, rename and merge, with undo.'],
];

export default async function () {
  return h('div', null, h('h2', null, 'Library cleanup'),
    h('p', { class: 'muted' }, 'Back up your music folder before changing files. Nothing is changed until you approve it, and every change can be undone.'),
    h('div', { class: 'grid', style: { gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))' } },
      CARDS.map(([href, t, d]) => h('a', { href, class: 'card', style: { display: 'block' } }, h('b', null, t), h('p', { class: 'muted small' }, d)))));
}
