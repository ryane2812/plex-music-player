// Picking several songs, albums or artists to edit together.
export const sel = { active: false, items: new Map() }; // "artist:12" -> { kind, id, label }
const listeners = new Set();
const fire = () => listeners.forEach((f) => f());
export const onSelect = (f) => { listeners.add(f); return () => listeners.delete(f); };
export const isPicked = (kind, id) => sel.items.has(kind + ':' + id);
export function toggle(kind, id, label) {
  const k = kind + ':' + id;
  if (sel.items.has(k)) sel.items.delete(k); else sel.items.set(k, { kind, id, label: label || '' });
  fire();
}
export function setActive(on) { sel.active = on; fire(); }
export function clearAll() { sel.items.clear(); fire(); }
export function done() { sel.active = false; sel.items.clear(); fire(); }
