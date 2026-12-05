// CueCut board page: a review folder whose review.json lists `items` (pictures) instead of a cut. Every item is shown
// large, one under another, with its notes and a field for a new one. A note is on an item: its `cue` is the item's
// id and its `t` the item's position. An item with no open note passes; Approve passes the whole board. The round
// (hand back, approve, withdraw) works as on the cut page and the agent answers from the command line as for a cut.
import {t, tf, toggleLang} from './i18n.js';

const $ = (id) => document.getElementById(id);
const S = {cfg: null, state: {}, notes: [], round: null, filter: 'all', gate: ''};
const ACTIVE = new Set(['open', 'doing']);

async function api(path, opts = {}) {
  const r = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined});
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.error || `${r.status}`);
  return body;
}
let toastTimer;
function toast(msg, err = false) {
  const el = $('toast');
  el.textContent = msg;
  el.className = 'toast show' + (err ? ' err' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.className = 'toast'), err ? 6000 : 2200);
}
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const notesOf = (id) => S.notes.filter((n) => n.cue === id);
const openOf = (id) => notesOf(id).filter((n) => ACTIVE.has(n.status)).length;

// ------------------------------------------------------------------------------------------------ items
function renderFilters() {
  const keys = [['all', 'itemsAll'], ['noted', 'itemsNoted'], ['clear', 'itemsClear']];
  $('filters').innerHTML = keys.map(([k, label]) =>
    `<button class="ghost toggle${S.filter === k ? ' on' : ''}" data-filter="${k}">${esc(t(label))}</button>`).join('');
}
function noteHtml(n) {
  const acts = [];
  if (n.status === 'done') acts.push(`<button data-status="checked" data-id="${n.id}">${esc(t('markChecked'))}</button>`);
  if (n.status === 'done' || n.status === 'checked') acts.push(`<button class="ghost" data-status="open" data-id="${n.id}">${esc(t('reopen'))}</button>`);
  if (n.status === 'open') acts.push(`<button class="ghost" data-delete="${n.id}">${esc(t('delete'))}</button>`);
  return `<div class="note s-${n.status}">
    <div class="note-head"><span class="badge s-${n.status}">${esc(t(n.status))}</span><span class="muted">${esc(n.id)}</span></div>
    <div class="note-text">${esc(n.text)}</div>
    ${n.reply ? `<div class="note-reply"><span class="muted">${esc(t('agentSays'))}:</span> ${esc(n.reply)}</div>` : ''}
    ${acts.length ? `<div class="note-actions">${acts.join('')}</div>` : ''}</div>`;
}
// The pictures are drawn once per configuration (buildItems); a change of notes, filter or language updates each
// item's badge, notes and field in place (renderItems), so the page keeps its scroll position and loaded pictures.
function buildItems() {
  $('items').innerHTML = (S.cfg?.items || []).map((it, i) => {
    const imgs = it.images.map((u) => u ? `<a href="${esc(u)}" target="_blank" rel="noopener"><img src="${esc(u)}" alt="" loading="lazy"></a>`
      : `<div class="board-missing muted" data-missing></div>`).join('');
    return `<section class="board-item" data-item="${esc(it.id)}">
      <header><strong>${esc(it.label)}</strong><span class="muted">${esc(it.sub)}</span><span class="badge"></span></header>
      <div class="board-images">${imgs}</div>
      <div class="board-notes"></div>
      <form class="board-composer" data-item="${esc(it.id)}" data-index="${i}">
        <textarea rows="1"></textarea><button type="submit" class="primary"></button>
      </form></section>`;
  }).join('');
}
function renderItems() {
  const items = S.cfg?.items || [];
  $('count').textContent = ` ${items.length} · ${t('itemRedo')} ${items.filter((it) => openOf(it.id)).length}`;
  for (const sec of $('items').querySelectorAll('.board-item')) {
    const id = sec.dataset.item, open = openOf(id), notes = notesOf(id);
    sec.hidden = !(S.filter === 'all' || (S.filter === 'noted') === notes.length > 0);
    sec.classList.toggle('redo', !!open);
    const badge = sec.querySelector('.badge');
    badge.className = `badge ${open ? 's-open' : 's-checked'}`;
    badge.textContent = t(open ? 'itemRedo' : 'itemOk');
    sec.querySelector('.board-notes').innerHTML = notes.map(noteHtml).join('');
    sec.querySelector('textarea').placeholder = t('boardPlaceholder');
    sec.querySelector('.board-composer button').textContent = t('boardAdd');
    for (const m of sec.querySelectorAll('[data-missing]')) m.textContent = t('missingImage');
  }
}

async function addNote(form) {
  const ta = form.querySelector('textarea');
  const text = ta.value.trim();
  if (!text) return;
  try {
    await api('/api/notes', {method: 'POST', body: {t: Number(form.dataset.index), text, cue: form.dataset.item}});
    ta.value = '';
    await loadNotes();
    await loadRound();
  } catch (e) { toast(`${t('error')}: ${e.message}`, true); }
}

// ------------------------------------------------------------------------------------------------ the round
async function roundAction(action, done) {
  try {
    const r = await fetch('/api/round', {method: 'POST', body: JSON.stringify({action}),
      headers: {'Content-Type': 'application/json', 'X-CueCut-Reviewer': 'page'}});
    const body = await r.json().catch(() => ({}));
    S.gate = body.gate ? tf('gateRefused', {g: body.gate}) + (body.output ? `\n${body.output}` : '') : '';
    if (!r.ok) { renderRound(); throw new Error(body.error || `${r.status}`); }
    S.round = body;
    renderRound();
    toast(t(done));
  } catch (e) { toast(`${t('error')}: ${e.message}`, true); }
}
function renderRound() {
  const r = S.round, box = $('round');
  box.hidden = !r;
  if (!r) return;
  const clock = (s) => (s || '').slice(11, 16);
  const hb = $('handback'), ap = $('approve'), ro = $('reopen');
  let line, msg = '';
  hb.hidden = ap.hidden = r.turn === 'approved';
  ro.hidden = r.turn !== 'approved';
  hb.disabled = false;
  if (r.turn === 'approved') {
    line = tf('approvedAt', {t: clock(r.approved.at), c: r.approved.cut});
  } else if (r.turn === 'agent') {
    line = r.taken ? tf('pickedUp', {t: clock(r.taken)}) : tf('handedBack', {t: clock(r.handed_back)});
    hb.textContent = r.added ? tf('handBackAgain', {n: r.added}) : t('handedBackBtn');
    hb.disabled = !r.added;
  } else {
    line = t('yourMove') + (r.to_check ? ` · ${tf('toCheck', {n: r.to_check})}` : '');
    hb.textContent = r.open_notes ? tf('handBackN', {n: r.open_notes}) : t('handBack');
    if (r.message) msg = `${t('agentSays')}: ${r.message}`;
    else if (r.approved && !r.approved.current) msg = t('earlier');
  }
  $('round-state').textContent = `${tf('roundN', {n: r.round})} · ${line}`;
  $('round-msg').textContent = msg;
  $('round-warn').textContent = [S.gate, S.cfg?.untrusted ? tf('untrusted', {cmd: S.cfg.trustCmd}) : '']
    .filter(Boolean).join('\n');
  ap.textContent = t('approveBoard');
  ap.disabled = !r.approve_allowed;
  ap.title = r.open_notes ? tf('approveBlocked', {n: r.open_notes}) : '';
  ro.textContent = t('withdraw');
  box.dataset.turn = r.turn;
}

// ------------------------------------------------------------------------------------------------ loading
async function loadNotes() {
  S.notes = (await api('/api/notes')).notes || [];
  renderItems();
}
async function loadRound() {
  S.round = await api('/api/round').catch(() => null);
  renderRound();
}
function renderAll() {
  $('title').textContent = S.cfg?.title || 'CueCut';
  document.title = `${S.cfg?.title || 'CueCut'} · CueCut`;
  $('hint').textContent = t('boardHint');
  $('langbtn').textContent = t('lang');
  renderFilters();
  renderItems();
  renderRound();
}
async function poll() {
  try {
    const st = await api('/api/state');
    const prev = S.state;
    S.state = st;
    $('live').className = 'dot' + (st.error ? ' err' : '');
    $('live').title = st.error || '';
    if (st.boot !== prev.boot) { S.cfg = await api('/api/config'); buildItems(); renderAll(); }
    if (st.notes !== prev.notes) await loadNotes();
    if (st.notes !== prev.notes || st.round !== prev.round) await loadRound();
  } catch { /* server restarting */ }
  setTimeout(poll, 1500);
}

// ------------------------------------------------------------------------------------------------ events
document.addEventListener('submit', (e) => {
  const f = e.target.closest('.board-composer');
  if (!f) return;
  e.preventDefault();
  addNote(f);
});
document.addEventListener('keydown', (e) => {
  const f = e.target.closest?.('.board-composer');
  if (f && e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); addNote(f); }
});
document.addEventListener('click', async (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  try {
    if (b.dataset.filter) { S.filter = b.dataset.filter; renderFilters(); renderItems(); return; }
    if (b.dataset.status) { await api(`/api/notes/${b.dataset.id}`, {method: 'PATCH', body: {status: b.dataset.status}}); await loadNotes(); await loadRound(); return; }
    if (b.dataset.delete) {
      if (!confirm(`${t('confirmDelete')} ${b.dataset.delete}?`)) return;
      await api(`/api/notes/${b.dataset.delete}`, {method: 'DELETE'});
      await loadNotes(); await loadRound(); return;
    }
  } catch (err) { toast(`${t('error')}: ${err.message}`, true); return; }
  if (b.id === 'handback') return roundAction('handback', 'handedToast');
  if (b.id === 'approve') { if (confirm(t('confirmApproveBoard'))) roundAction('approve', 'approvedToast'); return; }
  if (b.id === 'reopen') return roundAction('reopen', 'reopenedToast');
  if (b.id === 'langbtn') { toggleLang(); renderAll(); }
});

poll();
