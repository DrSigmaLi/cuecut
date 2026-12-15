// CueCut board page: a review folder whose review.json lists `items` (pictures) instead of a cut. Every item is shown
// large, one under another, with its notes and a field for a new one. A note is on an item: its `cue` is the item's
// id and its `t` the item's position. An item with no open note passes; Approve passes the whole board. The round
// (hand back, approve, withdraw) works as on the cut page and the agent answers from the command line as for a cut.
import {t, tf, toggleLang, defaultLang, lang as uiLang} from './i18n.js';

const $ = (id) => document.getElementById(id);
const S = {cfg: null, state: {}, notes: [], round: null, filter: 'all', gate: '', picks: []};
// Pick mode (review.json `pick`): the reviewer picks `count` items in rank order. The tray under the header holds the
// ranks; each item has a Pick button. Approve takes exactly `count` picks; a hand-back needs a note.
const pickMode = () => !!S.cfg?.pick;
// Pick mode opens brief: each item's label and its pictures at one size. Details (top right) adds its `fields`,
// `sub` and the small-size previews. The choice is kept per browser.
const DETAIL_KEY = 'cuecut:pickDetails';
let details = false;
try { details = localStorage.getItem(DETAIL_KEY) === '1'; } catch { /* storage blocked: stay brief */ }
function applyDetails() {
  const b = $('detailbtn');
  b.hidden = !pickMode();
  document.body.classList.toggle('pick-brief', pickMode() && !details);
  b.textContent = t(details ? 'hideDetails' : 'showDetails');
  b.classList.toggle('on', details);
}
const labelOf = (id) => (S.cfg?.items || []).find((it) => it.id === id)?.label || id;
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
// A page note (0.4.7) is on no item: its cue is empty. It says something about the whole board ("none of these work")
// and is handed back like an item's note; in pick mode an approval records it beside the picks.
const pageNotes = () => S.notes.filter((n) => !n.cue);
// An item's note field stays folded behind a small Note button until it is wanted (0.4.7: an open field under every
// card took a row of each card). Open fields are kept across renders.
const composing = new Set();
const openOf = (id) => notesOf(id).filter((n) => ACTIVE.has(n.status)).length;
// Quick tags (board, not pick): one click writes a note on the item with the tag's key as its category and its label
// as the text ("label: text" when the item's note field holds text); a second click takes back that note while it is
// open. review.json `tags` replaces the page's own set, [] shows none.
const DEFAULT_TAGS = ['redo', 'weak', 'simple', 'busy', 'wrong'];
const tagsOf = () => pickMode() ? []
  : Array.isArray(S.cfg?.tags) ? S.cfg.tags : DEFAULT_TAGS.map((key) => ({key, label: t(`tag_${key}`)}));
const tagLabel = (key) => tagsOf().find((g) => g.key === key)?.label
  || (DEFAULT_TAGS.includes(key) ? t(`tag_${key}`) : key);
const tagNote = (id, key) => notesOf(id).find((n) => n.category === key && ACTIVE.has(n.status));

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
    <div class="note-head"><span class="badge s-${n.status}">${esc(t(n.status))}</span>${n.category
      ? `<span class="badge tag">${esc(tagLabel(n.category))}</span>` : ''}<span class="muted">${esc(n.id)}</span></div>
    <div class="note-text">${esc(n.text)}</div>
    ${n.reply ? `<div class="note-reply"><span class="muted">${esc(t('agentSays'))}:</span> ${esc(n.reply)}</div>` : ''}
    ${acts.length ? `<div class="note-actions">${acts.join('')}</div>` : ''}</div>`;
}
// The pictures are drawn once per configuration (buildItems); a change of notes, filter or language updates each
// item's badge, notes and field in place (renderItems), so the page keeps its scroll position and loaded pictures.
function buildItems() {
  let group = null;
  $('items').classList.toggle('pick-grid', pickMode());  // pick mode: cards side by side, as many as the width holds
  $('items').innerHTML = (S.cfg?.items || []).map((it, i) => {
    const imgs = it.images.map((u) => u ? `<a href="${esc(u)}" target="_blank" rel="noopener"><img src="${esc(u)}" alt="" loading="lazy"></a>`
      : `<div class="board-missing muted" data-missing></div>`).join('');
    const first = it.images.find(Boolean);
    const sizes = first && (S.cfg.sizes || []).length
      ? `<div class="board-sizes">${S.cfg.sizes.map((w) => `<figure><img src="${esc(first)}" alt="" style="width:${w}px"><figcaption class="muted">${w} px</figcaption></figure>`).join('')}</div>` : '';
    const fields = (it.fields || []).length
      ? `<dl class="board-fields">${it.fields.map((f) => `<dt>${esc(f.label)}</dt><dd>${esc(f.value)}</dd>`).join('')}</dl>` : '';
    const head = it.group && it.group !== group ? `<h2 class="board-group">${esc(it.group)}</h2>` : '';
    group = it.group || group;
    return `${head}<section class="board-item" data-item="${esc(it.id)}">
      <header><strong>${esc(it.label)}</strong><span class="muted">${esc(it.sub)}</span><span class="badge"></span>
        <span class="tag-row" data-tags="${esc(it.id)}"></span>
        <button class="ghost note-btn" data-note-open="${esc(it.id)}"></button>
        ${pickMode() ? `<button class="pick-btn" data-pick="${esc(it.id)}"></button>` : ''}</header>
      ${fields}
      ${imgs ? `<div class="board-images">${imgs}</div>` : ''}${sizes}
      <div class="board-notes"></div>
      <form class="board-composer" data-item="${esc(it.id)}" data-index="${i}" hidden>
        <textarea rows="1"></textarea><button type="submit" class="primary"></button>
      </form></section>`;
  }).join('');
}
function renderItems() {
  const items = S.cfg?.items || [];
  $('count').textContent = pickMode() ? ` ${items.length} · ${tf('pickedOf', {n: S.picks.length, k: S.cfg.pick.count})}`
    : ` ${items.length} · ${t('itemRedo')} ${items.filter((it) => openOf(it.id)).length}`;
  for (const sec of $('items').querySelectorAll('.board-item')) {
    const id = sec.dataset.item, open = openOf(id), notes = notesOf(id);
    sec.hidden = !(S.filter === 'all' || (S.filter === 'noted') === notes.length > 0);
    sec.classList.toggle('redo', !!open);
    const badge = sec.querySelector('.badge');
    badge.className = `badge ${open ? 's-open' : 's-checked'}`;
    badge.textContent = t(open ? 'itemRedo' : 'itemOk');
    sec.querySelector('.board-notes').innerHTML = notes.map(noteHtml).join('');
    sec.querySelector('textarea').placeholder = t(pickMode() ? 'pickPlaceholder' : 'boardPlaceholder');
    sec.querySelector('.board-composer button').textContent = t('boardAdd');
    sec.querySelector('.board-composer').hidden = !composing.has(id);
    const nb = sec.querySelector('.note-btn');
    nb.textContent = composing.has(id) ? t('noteClose') : t('noteOpen');
    nb.classList.toggle('on', composing.has(id));
    const tags = tagsOf(), row = sec.querySelector('.tag-row');
    row.hidden = !tags.length;
    row.innerHTML = tags.map((g) => {
      const n = tagNote(id, g.key);
      return `<button class="ghost tag-btn${n ? ' on' : ''}" data-tag="${esc(g.key)}" data-item="${esc(id)}"
        title="${esc(t(n ? 'tagUndo' : 'tagAdd'))}">${esc(g.label)}</button>`;
    }).join('');
    for (const m of sec.querySelectorAll('[data-missing]')) m.textContent = t('missingImage');
    const pb = sec.querySelector('.pick-btn');
    if (pb) {
      const rank = S.picks.indexOf(id) + 1;
      pb.textContent = rank ? tf('pickedRank', {n: rank}) : t('pickThis');
      pb.className = 'pick-btn' + (rank ? ' on' : '');
      pb.disabled = S.round?.turn === 'approved' || (!rank && S.picks.length >= S.cfg.pick.count);
      sec.classList.toggle('picked', !!rank);
      badge.hidden = true;  // in pick mode the pick, not pass/redo, is what an item shows
    }
  }
  renderTray();
  renderPageNotes();
}
function renderPageNotes() {
  const list = pageNotes();
  $('pagenotes-list').innerHTML = list.map(noteHtml).join('');
  $('pagenotes').classList.toggle('has', list.length > 0);
  $('pagenote-label').textContent = t('pageNoteLabel');
  $('pagenote').placeholder = t(pickMode() ? 'pageNotePick' : 'pageNoteBoard');
  $('pagenote-add').textContent = t('boardAdd');
}
function renderTray() {
  const tray = $('tray');
  tray.hidden = !pickMode();
  if (!pickMode()) return;
  const n = S.cfg.pick.count, locked = S.round?.turn === 'approved';
  const slots = Array.from({length: n}, (_, i) => {
    const id = S.picks[i];
    if (!id) return `<div class="pick-slot empty"><span class="rk">${i + 1}</span><span class="muted">${esc(t('pickEmpty'))}</span></div>`;
    return `<div class="pick-slot"><span class="rk">${i + 1}</span><strong>${esc(labelOf(id))}</strong>
      ${locked ? '' : `<button class="ghost" data-move="${i}" data-dir="-1" ${i ? '' : 'disabled'}>↑</button>
      <button class="ghost" data-move="${i}" data-dir="1" ${i < S.picks.length - 1 ? '' : 'disabled'}>↓</button>
      <button class="ghost" data-unpick="${esc(id)}">✕</button>`}</div>`;
  });
  tray.innerHTML = `<span class="muted">${esc(tf('pickTray', {n}))}</span>${slots.join('')}`;
}
async function setPicks(picks) {
  try {
    const r = await fetch('/api/picks', {method: 'POST', body: JSON.stringify({picks}),
      headers: {'Content-Type': 'application/json', 'X-CueCut-Reviewer': 'page'}});
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.error || `${r.status}`);
    S.picks = body.picks;
    renderItems();
    await loadRound();
  } catch (e) { toast(`${t('error')}: ${e.message}`, true); }
}
async function loadPicks() {
  if (!pickMode()) return;
  S.picks = (await api('/api/picks')).picks || [];
  renderItems();
}

async function addNote(form) {
  const ta = form.querySelector('textarea');
  const text = ta.value.trim();
  if (!text) return;
  const page = form.id === 'pagecomposer';
  try {
    await api('/api/notes', {method: 'POST', body: page ? {t: 0, text, cue: null}
      : {t: Number(form.dataset.index), text, cue: form.dataset.item}});
    ta.value = '';
    if (!page) composing.delete(form.dataset.item);
    await loadNotes();
    await loadRound();
  } catch (e) { toast(`${t('error')}: ${e.message}`, true); }
}

async function quickTag(id, key) {
  const old = tagNote(id, key), label = tagLabel(key);
  if (old) {  // a second click takes the tag back, while the agent has not started on it
    if (old.status !== 'open') { toast(t('tagTaken')); return; }
    if (old.text !== label && !confirm(`${t('confirmDelete')} ${old.id}?\n${old.text}`)) return;
    await api(`/api/notes/${old.id}`, {method: 'DELETE'});
  } else {
    const form = document.querySelector(`.board-composer[data-item="${CSS.escape(id)}"]`);
    const ta = form?.querySelector('textarea'), typed = composing.has(id) ? (ta?.value.trim() || '') : '';
    const index = (S.cfg?.items || []).findIndex((it) => it.id === id);
    await api('/api/notes', {method: 'POST', body: {t: Math.max(index, 0), cue: id, category: key,
      text: typed ? `${label}${t('tagSep')}${typed}` : label}});
    if (typed) { ta.value = ''; composing.delete(id); }
  }
  await loadNotes();
  await loadRound();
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
  } else if (r.turn === 'wip') {
    // the agent shows the board but has not offered it: notes may be written, hand-back and approval wait for `ready`
    line = t('inProgress');
    hb.textContent = t('handBack');
    hb.disabled = true;
    hb.title = t('inProgressTip');
    if (r.message) msg = `${t('agentSays')}: ${r.message}`;
  } else {
    hb.title = '';
    line = t('yourMove') + (r.to_check ? ` · ${tf('toCheck', {n: r.to_check})}` : '');
    hb.textContent = pickMode() ? tf('handBackPicks', {n: r.open_notes})
      : r.open_notes ? tf('handBackN', {n: r.open_notes}) : t('handBack');
    if (pickMode()) hb.disabled = !r.open_notes;
    if (r.message) msg = `${t('agentSays')}: ${r.message}`;
    else if (r.approved && !r.approved.current) msg = t('earlier');
  }
  $('round-state').textContent = `${tf('roundN', {n: r.round})} · ${line}`;
  $('round-msg').textContent = msg;
  $('round-warn').textContent = [S.gate, S.cfg?.untrusted ? tf('untrusted', {cmd: S.cfg.trustCmd}) : '']
    .filter(Boolean).join('\n');
  ap.textContent = pickMode() ? tf('approvePicks', {n: S.cfg.pick.count}) : t('approveBoard');
  ap.disabled = !r.approve_allowed;
  ap.title = r.turn === 'wip' ? t('inProgressTip') : pickMode() ?(r.approve_allowed ? '' : tf('pickTray', {n: S.cfg.pick.count}))
    : r.open_notes ? tf('approveBlocked', {n: r.open_notes}) : '';
  if (pickMode()) renderItems();  // the pick buttons lock while the picks are approved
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
  document.documentElement.lang = uiLang() === 'zh' ? 'zh-CN' : 'en';
  $('title').textContent = S.cfg?.title || 'CueCut';
  document.title = `${S.cfg?.title || 'CueCut'} · CueCut`;
  $('hint').textContent = pickMode() ? tf('pickHint', {n: S.cfg.pick.count}) : t('boardHint');
  $('langbtn').textContent = t('lang');
  applyDetails();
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
    if (st.boot !== prev.boot) { S.cfg = await api('/api/config'); defaultLang(S.cfg.uiLang); buildItems(); renderAll(); }
    if (st.notes !== prev.notes) await loadNotes();
    if (st.ranked !== prev.ranked) await loadPicks();
    if (st.notes !== prev.notes || st.round !== prev.round || st.ranked !== prev.ranked) await loadRound();
  } catch { /* server restarting */ }
  setTimeout(poll, 1500);
}

// ------------------------------------------------------------------------------------------------ events
document.addEventListener('submit', (e) => {
  const f = e.target.closest('.board-composer, .page-composer');
  if (!f) return;
  e.preventDefault();
  addNote(f);
});
document.addEventListener('keydown', (e) => {
  const f = e.target.closest?.('.board-composer, .page-composer');
  if (f && e.key === 'Escape' && f.dataset.item) { composing.delete(f.dataset.item); renderItems(); return; }
  if (f && e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); addNote(f); }
});
document.addEventListener('click', async (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  try {
    if (b.dataset.filter) { S.filter = b.dataset.filter; renderFilters(); renderItems(); return; }
    if (b.dataset.tag) return await quickTag(b.dataset.item, b.dataset.tag);
    if (b.dataset.noteOpen) {
      const id = b.dataset.noteOpen;
      if (composing.has(id)) composing.delete(id); else composing.add(id);
      renderItems();
      if (composing.has(id)) document.querySelector(`.board-composer[data-item="${CSS.escape(id)}"] textarea`)?.focus();
      return;
    }
    if (b.dataset.pick) {
      const id = b.dataset.pick;
      return setPicks(S.picks.includes(id) ? S.picks.filter((p) => p !== id) : [...S.picks, id]);
    }
    if (b.dataset.unpick) return setPicks(S.picks.filter((p) => p !== b.dataset.unpick));
    if (b.dataset.move) {
      const i = Number(b.dataset.move), j = i + Number(b.dataset.dir), p = [...S.picks];
      [p[i], p[j]] = [p[j], p[i]];
      return setPicks(p);
    }
    if (b.dataset.status) { await api(`/api/notes/${b.dataset.id}`, {method: 'PATCH', body: {status: b.dataset.status}}); await loadNotes(); await loadRound(); return; }
    if (b.dataset.delete) {
      if (!confirm(`${t('confirmDelete')} ${b.dataset.delete}?`)) return;
      await api(`/api/notes/${b.dataset.delete}`, {method: 'DELETE'});
      await loadNotes(); await loadRound(); return;
    }
  } catch (err) { toast(`${t('error')}: ${err.message}`, true); return; }
  if (b.id === 'handback') return roundAction('handback', 'handedToast');
  if (b.id === 'approve') {
    const ask = pickMode() ? `${tf('confirmApprovePicks', {n: S.cfg.pick.count})}\n${S.picks.map((p, i) => `${i + 1}. ${labelOf(p)}`).join('\n')}`
      : t('confirmApproveBoard');
    if (confirm(ask)) roundAction('approve', 'approvedToast');
    return;
  }
  if (b.id === 'reopen') return roundAction('reopen', 'reopenedToast');
  if (b.id === 'detailbtn') {
    details = !details;
    try { localStorage.setItem(DETAIL_KEY, details ? '1' : '0'); } catch { /* not kept */ }
    applyDetails();
    return;
  }
  if (b.id === 'langbtn') { toggleLang(); renderAll(); }
});

poll();
