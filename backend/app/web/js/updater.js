// "Update now": ask the server to update itself (through Watchtower), wait for it to come back, then reload.
import { api } from './api.js';

export async function updateNow(say) {
  let before = null;
  try { before = (await api.updateCheck(true)).built_at; } catch (e) {}
  say('Asking the server to update…');
  await api.updateApply();
  say('Updating. The server restarts for a moment…');
  const t0 = Date.now();
  while (Date.now() - t0 < 6 * 60 * 1000) {
    await new Promise((r) => setTimeout(r, 4000));
    try {
      const r = await api.updateCheck(true);
      if (r.built_at && r.built_at !== before) { say('Updated. Reloading…'); setTimeout(() => location.reload(), 600); return true; }
      if (!r.available) { say('Already up to date.'); return false; }
    } catch (e) { /* the server is restarting */ }
  }
  say('Still waiting. Watchtower checks every 5 minutes, or check the stack in Dockge.');
  return false;
}
