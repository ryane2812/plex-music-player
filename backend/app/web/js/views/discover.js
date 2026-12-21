import { api } from '../api.js';
import { h, toast } from '../ui.js';
import { ytCard } from '../ytcard.js';

export default async function () {
  const root = h('div', { class: 'stack' }, h('h2', null, 'Discover'));
  let st;
  try { st = await api.ytmStatus(); } catch (e) { root.append(h('p', { class: 'err' }, e.message)); return root; }
  if (!st.connected) {
    root.append(h('p', { class: 'muted' }, 'Connect your YouTube Music account first.'), h('a', { class: 'btn primary', href: '#/settings' }, 'Open Settings'));
    return root;
  }
  let tab = 'for-you';
  const jobs = h('div', { class: 'stack' });
  const body = h('div', { class: 'stack' });
  const tabs = h('div', { class: 'chips' });
  const chip = (key, label) => h('button', { class: 'btn' + (tab === key ? ' sel' : ''), onclick: (e) => { tab = key; [...tabs.children].forEach((c) => c.classList.remove('sel')); e.currentTarget.classList.add('sel'); show(); } }, label);
  tabs.append(chip('for-you', 'For you'), chip('new', 'New from your artists'));
  const diag = h('pre', { class: 'small muted', style: { whiteSpace: 'pre-wrap' } });
  const diagBtn = h('button', { class: 'btn small', title: 'Shows which YouTube account these settings are signed in to and what it returns' }, 'Not your feed? Check connection');
  diagBtn.onclick = async () => { diagBtn.disabled = true; diag.textContent = 'Checking…'; try { diag.textContent = JSON.stringify(await api.ytmDiagnose(), null, 1); } catch (e) { diag.textContent = e.message; } diagBtn.disabled = false; };
  root.append(tabs, jobs, h('div', { class: 'row' }, diagBtn), diag, body);

  const card = (it, extra = {}) => ytCard(it, { onQueued: loadJobs, ...extra });

  const show = async () => {
    body.replaceChildren(h('p', { class: 'muted' }, tab === 'new' ? 'Looking…' : 'Loading your YouTube Music feed… this can take a few seconds.'));
    try {
      if (tab === 'for-you') {
        const r = await api.ytmDiscover();
        const who = h('p', { class: 'muted small' }, (r.account ? `Signed in to YouTube Music as ${r.account}. ` : '') + (r.hidden && r.hidden.length ? `Hid YouTube's general shelves (${r.hidden.join(', ')}). ` : '') + `Shelves shown: ${r.shelves.map((s) => s.title).join(', ') || 'none'}.`);
        body.replaceChildren(who, ...r.shelves.map((sh) => h('div', { class: 'stack' }, h('h3', null, sh.title), h('div', { class: 'ygrid' }, ...sh.items.map(card)))));
        if (!r.shelves.length) body.append(h('p', { class: 'muted' }, 'YouTube Music gave no shelves made for you. If the name above is not your account, paste fresh headers in Settings while signed in to the right one.'));
      } else {
        const r = await api.ytmNew();
        const st = r.status || {};
        const running = st.running;
        const refresh = h('button', { class: 'btn' }, running ? `Checking artists… ${st.done} of ${st.total}${st.artist ? ' (' + st.artist + ')' : ''}` : 'Look for new releases now');
        refresh.disabled = !!running;
        refresh.onclick = async () => { await api.ytmNewRefresh(); toast('Checking all your library artists. This can take a while; you can leave this page.'); setTimeout(show, 3000); };
        const grid = h('div', { class: 'ygrid' });
        const drop = (it) => [...grid.children].forEach((c) => { if (c.dataset.artist === it.artist) c.remove(); });
        grid.append(...r.items.map((it) => { const c = card(it, { onHide: (_, el) => el.remove(), onUnwatch: drop }); c.dataset.artist = it.artist; return c; }));
        const last = st.finished_at ? ` Last check: ${new Date(st.finished_at).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}.` : (st.checked_any ? '' : ' The first check runs tonight at about 1 AM, or press the button.');
        const about = h('p', { class: 'muted small' }, `This year's songs, EPs and albums by ${r.watched != null ? 'the ' + r.watched + ' artists' : 'the artists'} in your library that you do not have yet. Checked every night; releases that appear after the first check also show on Home.` + last + (st.error ? ' Last problem: ' + st.error : ''));
        const miss = (r.unmatched || []).length ? h('details', null, h('summary', { class: 'small muted' }, `${r.unmatched.length} artist${r.unmatched.length === 1 ? '' : 's'} not found on YouTube Music, so not checked`),
          h('p', { class: 'small muted' }, r.unmatched.join(', '))) : null;
        body.replaceChildren(about, h('div', { class: 'row' }, refresh), ...(miss ? [miss] : []), grid);
        if (!r.items.length) body.append(h('p', { class: 'muted' }, running ? 'Still looking…' : 'Nothing found yet.'));
        if (running) setTimeout(() => { if (root.isConnected && tab === 'new') show(); }, 5000);
      }
    } catch (e) { body.replaceChildren(h('p', { class: 'err' }, e.message)); }
  };

  const loadJobs = async () => {
    if (!root.isConnected) return;
    try {
      const list = await api.ytmJobs();
      jobs.replaceChildren(...(list.length ? [h('b', null, 'Downloads')] : []), ...list.slice(0, 6).map((j) => h('div', { class: 'row small' },
        h('span', { class: 'grow ellipsis' }, j.title), h('span', { class: j.state === 'error' ? 'err' : 'muted' },
          j.state === 'done' ? `Done, ${j.files} new file${j.files === 1 ? '' : 's'}${j.skipped ? `, ${j.skipped} skipped` : ''}${j.error ? ' (' + j.error + ')' : ''}` : j.state === 'error' ? 'Failed: ' + j.error : `${j.done} of ${j.total}`))));
      if (list.some((j) => j.state === 'queued' || j.state === 'downloading')) setTimeout(loadJobs, 4000);
    } catch { /* offline */ }
  };
  loadJobs();
  show();
  return root;
}
