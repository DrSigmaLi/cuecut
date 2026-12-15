// CueCut page. Plays the folder's media (or a Remotion composition), draws the waveform, lines and notes on one
// timeline, and keeps notes in sync with the server, which an agent answers from the command line.
import {t, tf, toggleLang, defaultLang, lang as uiLang} from './i18n.js';
import {cueRates, guessLang, rateStats, rateClass, windowRate, RATE_COLORS, fmtRate} from './speech_rate.js';

const $ = (id) => document.getElementById(id);
const S = {
  cfg: null, state: null, player: null, cues: [], rows: [], stats: null, lang: 'en', peaks: null,
  notes: [], filter: 'all', search: '', loop: false, sel: null, view: null, composing: null, editing: null,
  tab: 'notes', round: null, autoNote: true,
  choices: [], chFilter: 'all', chProblem: null, picker: null, previewing: null,
};
try { S.autoNote = localStorage.getItem('cuecut-autonote') !== '0'; } catch { /* storage blocked: on */ }

// ------------------------------------------------------------------------------------------------ utilities
const fmt = (s) => {
  if (s == null || !isFinite(s)) return '0:00.0';
  const m = Math.floor(s / 60), r = s - m * 60;
  return `${m}:${r.toFixed(1).padStart(4, '0')}`;
};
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
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
function highlight(parent, text, q) {
  if (!q) { parent.append(text); return; }
  const lo = text.toLowerCase();
  let i = 0, j;
  while ((j = lo.indexOf(q, i)) >= 0) {
    parent.append(text.slice(i, j), el('mark', null, text.slice(j, j + q.length)));
    i = j + q.length;
  }
  parent.append(text.slice(i));
}
const matches = (s) => !S.search || String(s || '').toLowerCase().includes(S.search);

// ------------------------------------------------------------------------------------------------ players
// Every player has the same small interface, so the rest of the page does not care what plays.
function mediaPlayer(host, cfg) {
  const isAudio = cfg.mode === 'audio';
  const m = document.createElement(isAudio ? 'audio' : 'video');
  m.src = cfg.media;
  m.preload = 'auto';
  m.playsInline = true;
  if (isAudio) {
    host.classList.add('audio');
    const p = el('div', 'prompter');
    p.append(el('div', 'prev'), el('div', 'cur'), el('div', 'next'));
    host.append(p, m);
  } else {
    host.append(m);
  }
  return {
    duration: () => (isFinite(m.duration) ? m.duration : S.peaks?.duration || 0),
    time: () => m.currentTime,
    seek: (s) => { m.currentTime = Math.max(0, s); },
    play: () => m.play().catch(() => {}),
    pause: () => m.pause(),
    playing: () => !m.paused && !m.ended,
    setRate: (r) => { m.playbackRate = r; },
    reload(url) {
      const at = m.currentTime, was = !m.paused;
      m.src = url;
      m.addEventListener('loadedmetadata', () => { m.currentTime = at; if (was) m.play().catch(() => {}); }, {once: true});
    },
    onReady: (fn) => m.addEventListener('loadedmetadata', fn),
    destroy: () => { m.pause(); m.remove(); },
    prompter: isAudio ? host.querySelector('.prompter') : null,
  };
}

// Text mode: a script with no recording. The whole text is the picture; a silent clock walks through it at speaking
// pace (the cue times the server estimated), so Space, the arrows, the loop and a note at the playhead work as with media.
function textPlayer(host) {
  host.classList.add('text');
  const doc = el('div', 'doc');
  host.append(doc);
  let now = 0, playing = false, rate = 1, last = 0;
  const dur = () => (S.cues.length ? S.cues[S.cues.length - 1].end + 0.5 : 0);
  const step = (ts) => {
    if (!playing) return;
    now = Math.min(dur(), now + ((ts - last) / 1000) * rate);
    last = ts;
    if (now >= dur()) playing = false; else requestAnimationFrame(step);
  };
  const player = {
    duration: dur,
    time: () => now,
    seek: (s) => { now = Math.max(0, Math.min(dur(), s)); },
    play: () => { if (!playing && S.cues.length) { if (now >= dur()) now = 0; playing = true; last = performance.now(); requestAnimationFrame(step); } },
    pause: () => { playing = false; },
    playing: () => playing,
    setRate: (r) => { rate = r; },
    reload: () => {},
    onReady: (fn) => setTimeout(fn, 0),
    destroy: () => { playing = false; doc.remove(); host.classList.remove('text'); },
    prompter: null,
    doc,
    render() {
      doc.textContent = '';
      let section = null;
      S.cues.forEach((c, i) => {
        if ((c.section || '') !== (section ?? '')) { section = c.section || ''; if (section) doc.append(el('h4', null, section)); }
        const row = el('div', 'dline');
        row.dataset.i = i;
        row.append(el('span', 'n', String(i + 1)), el('span', 't', c.text));
        row.onclick = () => { player.seek(c.start); };
        doc.append(row);
      });
      player.mark();
    },
    mark() {  // lines that carry a note
      for (const row of doc.querySelectorAll('.dline')) {
        const c = S.cues[+row.dataset.i];
        row.classList.toggle('noted', !!c && S.notes.some((n) => n.t >= c.start && n.t < c.end + 0.3 && n.status !== 'checked'));
      }
    },
  };
  player.render();
  return player;
}

async function remotionPlayer(host, bundleId) {
  window.remotion_staticBase = '/files';  // staticFile('x') -> /files/x, served from the review folder (or its root)
  const mod = await import(`/_bundle/remotion.js?b=${bundleId}`);
  const props = await api('/api/props');
  const box = el('div', 'remotion-host');
  host.append(box);
  const p = await mod.mount(box, props);
  return {...p, destroy: () => { p.destroy(); box.remove(); }, reload: () => {}};
}

async function mountPlayer() {
  const host = $('player');
  const at = S.player ? S.player.time() : 0;
  if (S.player) S.player.destroy();
  host.className = 'player';
  if (S.cfg.mode === 'remotion') {
    if (!S.state.bundle) { toast(S.state.error || 'bundle not built', true); return; }
    try {
      S.player = await remotionPlayer(host, S.state.bundle);
    } catch (e) {
      toast(`${t('error')}: ${e.message}`, true);
      return;
    }
  } else if (S.cfg.mode === 'text') {
    S.player = textPlayer(host);
  } else {
    S.player = mediaPlayer(host, S.cfg);
  }
  S.player.setRate(+$('speed').value);
  if (at) S.player.seek(at);
  S.player.onReady?.(() => drawTimeline());
}

// ------------------------------------------------------------------------------------------------ data
async function loadCues() {
  S.cues = await api('/api/cues');
  S.lang = S.cfg.lang || guessLang(S.cues);
  S.rows = cueRates(S.cues, S.lang);
  S.stats = rateStats(S.rows);
  renderCues();
  renderStats();
  S.player?.render?.();  // text mode: the document is the cues
}
async function loadPeaks() {
  S.peaks = S.cfg.waveform ? await api('/api/peaks').catch(() => null) : null;
  drawTimeline();
}
async function loadNotes(announce = false) {
  const before = new Map(S.notes.map((n) => [n.id, n]));
  S.notes = (await api('/api/notes')).notes;
  if (announce) {
    for (const n of S.notes) {
      const old = before.get(n.id);
      if (old && n.reply && n.reply !== old.reply) toast(`${n.id} ${t('answered')}: ${n.reply}`);
    }
  }
  renderNotes();
  S.player?.mark?.();
  drawTimeline();
}

// The bundle is older than a source it imports (saved during a build, or after a failed one): say so on the page.
function renderStale(s) {
  const bar = $('stale');
  bar.hidden = !s;
  if (!s) return;
  const hm = (ms) => new Date(ms).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
  bar.textContent = tf('stale', {file: s.file, source: hm(s.source), built: hm(s.built)})
    + (s.building ? ' ' + t('staleBuilding') : '');
}

async function poll() {
  try {
    const st = await api('/api/state');
    const prev = S.state;
    S.state = st;
    $('live').className = 'dot' + (st.error ? ' err' : st.stale ? ' stale' : '');
    $('live').title = st.error || (st.stale ? st.stale.file : '');
    renderStale(st.stale);
    if (st.error && st.error !== prev.error) toast(st.error, true);
    if (st.boot !== prev.boot || st.media !== prev.media) {
      S.cfg = await api('/api/config');
      renderBrief();
      if (S.cfg.mode === 'video' || S.cfg.mode === 'audio') { S.player?.reload(S.cfg.media); toast(t('newBuild')); }
    }
    if (st.bundle !== prev.bundle && st.bundle) { await mountPlayer(); toast(t('newBuild')); }
    if (st.props !== prev.props && S.cfg.mode === 'remotion' && S.player?.setProps) {
      S.player.setProps(await api('/api/props'));
      toast(t('reloaded'));
    }
    if (st.cues !== prev.cues) await loadCues();
    if (st.audio !== prev.audio) await loadPeaks();
    if (st.notes !== prev.notes) await loadNotes(true);
    if (st.choices !== prev.choices) await loadChoices();
    if (st.notes !== prev.notes || st.round !== prev.round || st.media !== prev.media || st.choices !== prev.choices) await loadRound();
  } catch { /* server restarting */ }
  setTimeout(poll, 1500);
}

// ------------------------------------------------------------------------------------------------ the round
// Whose move it is. The reviewer hands the round back here instead of telling the agent in a chat, and approves
// the cut here; `cuecut notes <folder> wait` on the agent's side returns at that moment.
async function loadRound() {
  S.round = await api('/api/round').catch(() => null);
  renderRound();
}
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
    // the agent shows the cut but has not offered it: notes may be written, hand-back and approval wait for `ready`
    line = t('inProgress');
    hb.textContent = t('handBack');
    hb.disabled = true;
    hb.title = ap.title = t('inProgressTip');
    if (r.message) msg = `${t('agentSays')}: ${r.message}`;
  } else {
    hb.title = '';
    line = t('yourMove') + (r.to_check ? ` · ${tf('toCheck', {n: r.to_check})}` : '');
    const items = r.open_notes + (r.picked_choices || 0);
    hb.textContent = !items ? t('handBack') : r.picked_choices ? tf('handBackItems', {n: items}) : tf('handBackN', {n: items});
    if (r.message) msg = `${t('agentSays')}: ${r.message}`;
    else if (r.approved && !r.approved.current) msg = t('earlier');
  }
  $('round-state').textContent = `${tf('roundN', {n: r.round})} · ${line}`;
  $('round-msg').textContent = msg;
  $('round-warn').textContent = [S.gate, S.cfg?.untrusted ? tf('untrusted', {cmd: S.cfg.trustCmd}) : '']
    .filter(Boolean).join('\n');
  ap.textContent = t('approve');
  ap.disabled = !r.approve_allowed;
  const blockedChoices = (r.open_choices || 0) + (r.picked_choices || 0);
  ap.title = r.turn === 'wip' ? t('inProgressTip') : [r.open_notes ? tf('approveBlocked', {n: r.open_notes}) : '',
    blockedChoices ? tf('approveBlockedChoices', {n: blockedChoices}) : ''].filter(Boolean).join(' · ');
  ro.textContent = t('withdraw');
  box.dataset.turn = r.turn;
}

// ------------------------------------------------------------------------------------------------ cue helpers
const cueAt = (s) => S.cues.find((c) => s >= c.start && s < c.end) || null;
function cueIndexBefore(s) {
  let i = -1;
  S.cues.forEach((c, k) => { if (c.start <= s + 1e-3) i = k; });
  return i;
}

// ------------------------------------------------------------------------------------------------ notes ui
// The note bar sits under the timeline and is always shown. Idle, it is dimmed and names the playhead's time; it
// becomes active on N, on Edit, on a click into its field, and (unless "Note on seek" is off) when a click or drag on
// the timeline ends: playback pauses there and the cursor is in the bar, so Enter adds the note at that time.
// While the bar is empty, Space and Left/Right still play and step (see keys()). Saving or cancelling makes it idle.
// Moving the playhead again while a new note is open moves the note's time and keeps what was typed.
function openComposer(note = null, at = null) {
  const p = S.player;
  if (!p) return;
  p.pause();
  const sel = S.sel;
  const t0 = note ? note.t : sel ? sel[0] : at ?? p.time();
  const t1 = note ? note.t2 : sel ? sel[1] : null;
  const cue = note ? S.cues.find((c) => c.id === note.cue) : cueAt(t0);
  const retarget = !note && S.composing && !S.composing.id;  // a new note already open: keep its text
  S.composing = {t: t0, t2: t1, cue: cue?.id || null, id: note?.id || null};
  $('composer').classList.remove('idle');
  $('composer-at').textContent = t1 != null ? `${t('newRange')} ${fmt(t0)} – ${fmt(t1)}` : `${t('newNote')} ${fmt(t0)}`;
  const sg = $('note-suggest');
  if (!retarget) {
    $('note-text').value = note?.text || '';
    sg.value = note?.suggest || '';
  }
  $('note-text').placeholder = t('placeholder');
  sg.hidden = !cue;
  sg.placeholder = cue ? `${t('suggest')}` : '';
  growNote();
  $('note-text').focus();
}
// play again: a new note bar left empty closes, so seeking to look is not a commitment to write
function playOn() {
  if (S.previewing) closePreview();
  const c = S.composing;
  if (c && !c.id && !$('note-text').value.trim() && !$('note-suggest').value.trim()) closeComposer();
  S.player?.play();
}
function growNote() {
  const ta = $('note-text');
  ta.style.height = 'auto';
  ta.style.height = `${Math.min(ta.scrollHeight + 2, 140)}px`;
}
function closeComposer() {
  S.composing = null;
  $('composer').classList.add('idle');
  $('note-text').value = '';
  $('note-suggest').value = '';
  $('note-suggest').hidden = true;
  growNote();
  document.activeElement?.blur();
}
// the idle bar names the playhead's time, and its field invites a note there
function idleComposer(now) {
  if (S.composing) return;
  const at = `${t('newNote')} ${fmt(now)}`;
  if ($('composer-at').textContent !== at) $('composer-at').textContent = at;
  if ($('note-text').placeholder !== t('placeholder')) $('note-text').placeholder = t('placeholder');
}
async function saveComposer() {
  const c = S.composing;
  const text = $('note-text').value.trim(), suggest = $('note-suggest').hidden ? '' : $('note-suggest').value.trim();
  if (!text && !suggest) { closeComposer(); return; }
  try {
    if (c.id) await api(`/api/notes/${c.id}`, {method: 'PATCH', body: {text, suggest}});
    else await api('/api/notes', {method: 'POST', body: {t: c.t, t2: c.t2, text, suggest, cue: c.cue}});
    closeComposer();
    S.sel = null;
    await loadNotes();
  } catch (e) { toast(`${t('error')}: ${e.message}`, true); }
}
async function setStatus(n, status) {
  try { await api(`/api/notes/${n.id}`, {method: 'PATCH', body: {status}}); await loadNotes(); }
  catch (e) { toast(`${t('error')}: ${e.message}`, true); }
}
async function deleteNote(n) {
  if (!confirm(`${t('confirmDelete')} ${n.id}?`)) return;
  try { await api(`/api/notes/${n.id}`, {method: 'DELETE'}); await loadNotes(); }
  catch (e) { toast(`${t('error')}: ${e.message}`, true); }
}

function renderFilters() {
  const box = $('filters');
  box.textContent = '';
  for (const f of ['all', 'open', 'doing', 'done', 'checked']) {
    const n = f === 'all' ? S.notes.length : S.notes.filter((x) => x.status === f).length;
    const b = el('button', S.filter === f ? 'on' : '', `${t(f)} ${n}`);
    b.onclick = () => { S.filter = f; renderNotes(); };
    box.append(b);
  }
}
function renderNotes() {
  renderFilters();
  const open = S.notes.filter((n) => n.status === 'open' || n.status === 'doing').length;
  $('opencount').textContent = open || '';
  const list = $('notes');
  list.textContent = '';
  const shown = S.notes.filter((n) => (S.filter === 'all' || n.status === S.filter)
    && (matches(n.text) || matches(n.reply) || matches(n.suggest)));
  if (!shown.length) { list.append(el('div', 'empty', t('noNotes'))); return; }
  for (const n of shown) {
    const card = el('div', `note s-${n.status}`);
    card.dataset.id = n.id;
    const head = el('div', 'note-head');
    const tc = el('button', 'tc', n.t2 != null ? `${fmt(n.t)} – ${fmt(n.t2)}` : fmt(n.t));
    tc.onclick = () => { S.player?.seek(n.t); if (n.t2 != null) S.sel = [n.t, n.t2]; drawTimeline(); };
    head.append(tc, el('span', null, n.id));
    if (n.author && n.author !== 'reviewer') head.append(el('span', null, n.author));
    head.append(el('span', `pill ${n.status}`, t(n.status)));
    card.append(head);
    const body = el('div', 'note-text');
    highlight(body, n.text || '', S.search);
    card.append(body);
    if (n.suggest) {
      const sg = el('div', 'note-suggest');
      sg.append(`${t('suggestLabel')}: `);
      highlight(sg, n.suggest, S.search);
      card.append(sg);
    }
    if (n.reply) {
      const r = el('div', 'note-reply');
      r.append('↳ ');
      highlight(r, n.reply, S.search);
      card.append(r);
    }
    const acts = el('div', 'note-actions');
    const btn = (label, fn, cls = '') => { const b = el('button', cls, label); b.onclick = fn; acts.append(b); };
    if (n.status === 'done') btn(t('markChecked'), () => setStatus(n, 'checked'));
    if (n.status === 'done' || n.status === 'checked') btn(t('reopen'), () => setStatus(n, 'open'));
    btn(t('edit'), () => openComposer(n));
    btn(t('delete'), () => deleteNote(n), 'danger');
    card.append(acts);
    list.append(card);
  }
  markHere();
}

function renderCues() {
  const list = $('cues');
  list.textContent = '';
  if (!S.cues.length) { list.append(el('div', 'empty', t('noCues'))); return; }
  S.cues.forEach((c, i) => {
    if (!matches(c.text)) return;
    const row = el('div', 'cue');
    row.dataset.i = i;
    const r = S.rows[i];
    const rate = el('span', 'rate', r.skip ? '—' : fmtRate(r.rate));
    rate.style.color = RATE_COLORS[r.skip ? 'skip' : rateClass(r.rate, S.stats.median)];
    const text = el('span');
    highlight(text, c.text, S.search);
    row.append(el('span', 'tc', fmt(c.start)), text, rate);
    row.onclick = () => S.player?.seek(c.start + 0.001);
    list.append(row);
  });
}

function renderStats() {
  const box = $('stats');
  box.textContent = '';
  const unit = S.lang === 'zh' ? t('unitZh') : t('unitEn');
  if (!S.cues.length) { box.append(el('div', 'empty', t('noCues'))); $('pacechip').textContent = ''; return; }
  const st = S.stats;
  $('pacechip').textContent = `${t('pace')} ${fmtRate(st.median)} ${unit}`;
  const grid = el('div', 'stat-grid');
  const stat = (v, label) => { const d = el('div', 'stat'); d.append(el('b', null, v), el('span', null, label)); grid.append(d); };
  stat(fmtRate(st.median), `${t('median')} ${unit}`);
  stat(fmtRate(st.net), `${t('net')} ${unit}`);
  stat(st.net ? String(Math.round(st.net * 60)) : '—', `${t('perMin')}`);
  stat(`${fmtRate(st.p10)}–${fmtRate(st.p90)}`, `p10–p90 ${unit}`);
  box.append(grid);
  const legend = el('div', 'legend');
  for (const k of ['fast', 'quick', 'ok', 'slow', 'skip']) {
    const n = S.rows.filter((r) => (r.skip ? 'skip' : rateClass(r.rate, st.median)) === k).length;
    const s = el('span');
    const sw = el('i');
    sw.style.background = RATE_COLORS[k];
    s.append(sw, `${t(k)} ${n}`);
    legend.append(s);
  }
  box.append(legend);
  if (S.sel) {
    const w = windowRate(S.rows, S.sel[0], S.sel[1]);
    box.append(el('h4', null, `${fmt(S.sel[0])} – ${fmt(S.sel[1])}`));
    box.append(el('div', null, `${t('net')} ${fmtRate(w.net)} · ${t('gross')} ${fmtRate(w.gross)} ${unit}`));
  }
  const ranked = S.rows.map((r, i) => ({...r, i})).filter((r) => !r.skip).sort((a, b) => b.rate - a.rate);
  const section = (title, rows) => {
    if (!rows.length) return;
    box.append(el('h4', null, title));
    for (const r of rows) {
      const d = el('div', 'cue');
      const rate = el('span', 'rate', fmtRate(r.rate));
      rate.style.color = RATE_COLORS[rateClass(r.rate, st.median)];
      d.append(el('span', 'tc', fmt(r.start)), el('span', null, r.text), rate);
      d.onclick = () => S.player?.seek(S.cues[r.i].start + 0.001);
      box.append(d);
    }
  };
  section(`${t('fast')} ↑`, ranked.slice(0, 5));
  section(`${t('slow')} ↓`, ranked.slice(-5).reverse());
}

// ------------------------------------------------------------------------------------------------ brief
// review.json `brief` (0.4.8): background the reviewer reads beside the work, one labelled block per row, in order.
function renderBrief() {
  const rows = S.cfg?.brief || [];
  $('brieftab').hidden = !rows.length;
  const box = $('brief');
  box.textContent = '';
  for (const r of rows) box.append(el('dt', null, r.label), el('dd', null, r.text || '—'));
}

function switchTab(name) {
  S.tab = name;
  for (const b of $('tabs').children) b.classList.toggle('on', b.dataset.tab === name);
  for (const p of ['notes', 'choices', 'cues', 'stats', 'brief']) $(`pane-${p}`).hidden = p !== name;
}

// ------------------------------------------------------------------------------------------------ choices
// Spots in the cut where the agent offers candidates (footage, a photo, a sound). The side panel lists the spots; a
// click on one opens the picker under the timeline, where its candidates are shown large, side by side. Hovering a
// card plays it muted in place, a click on the picture previews it over the player at the spot, and Pick (or the
// digit key) records the choice; the picker stays on the spot. The pick goes to the agent with the
// hand-back, and the agent puts it into the cut.
const CH_STATES = ['open', 'picked', 'settled', 'none'];
const CH_LABEL = {open: 'chOpen', picked: 'chPicked', settled: 'chSettled', none: 'chNone'};
async function loadChoices() {
  if (!S.cfg.choices) return;
  const body = await api('/api/choices').catch((e) => ({slots: [], problem: e.message}));
  S.choices = body.slots || [];
  S.chProblem = body.problem || null;
  renderChoices();
  renderPicker();
  drawTimeline();
}
const candOf = (s, id) => s.candidates.find((c) => c.id === id);
const slotsByTime = () => [...S.choices].sort((a, b) => a.t - b.t);
const cssUrl = (u) => `url("${u.replace(/"/g, '%22')}")`;
const thumbOf = (c) => c.thumbUrl || (c.kind === 'image' ? c.previewUrl : null);

function renderChoices() {
  const tab = $('choicestab');
  tab.hidden = !S.cfg?.choices;
  if (tab.hidden) return;
  const open = S.choices.filter((s) => s.state === 'open').length;
  $('choicecount').textContent = open || '';
  const fbox = $('chfilters');
  fbox.textContent = '';
  for (const f of ['all', 'open', 'picked', 'settled']) {
    const n = f === 'all' ? S.choices.length : S.choices.filter((s) => s.state === f).length;
    const b = el('button', S.chFilter === f ? 'on' : '', `${t(f === 'all' ? 'chAll' : CH_LABEL[f])} ${n}`);
    b.onclick = () => { S.chFilter = f; renderChoices(); };
    fbox.append(b);
  }
  if (S.choices.length) {
    const go = el('button', 'pk-go primary', t('chPickerOpen'));
    go.onclick = () => { const s = slotsByTime().find((x) => x.state === 'open') || slotsByTime()[0]; openPicker(s.id); };
    fbox.append(go);
  }
  const list = $('choices');
  list.textContent = '';
  if (S.chProblem) list.append(el('div', 'ch-problem', `${t('chProblem')}: ${S.chProblem}`));
  const shown = slotsByTime().filter((s) => (S.chFilter === 'all' || s.state === S.chFilter)
    && (matches(s.label) || matches(s.need) || matches(s.id) || s.candidates.some((c) => matches(c.title))));
  if (!shown.length) { list.append(el('div', 'empty', t('noChoices'))); return; }
  for (const s of shown) list.append(slotCard(s));
}
// One spot in the side panel: when, what is needed, its state, and a strip of small thumbnails. A click opens it in
// the picker.
function slotCard(s) {
  const card = el('div', `slot st-${s.state}` + (S.picker === s.id ? ' on' : ''));
  card.dataset.id = s.id;
  const head = el('div', 'slot-head');
  const tc = el('button', 'tc', s.t2 != null ? `${fmt(s.t)} – ${fmt(s.t2)}` : fmt(s.t));
  tc.onclick = (e) => { e.stopPropagation(); S.player?.seek(s.t); drawTimeline(); };
  const label = el('b');
  highlight(label, s.label || s.id, S.search);
  head.append(tc, el('span', null, s.id), label, el('span', `pill ch-${s.state}`, t(CH_LABEL[s.state])));
  card.append(head);
  if (s.need) { const d = el('div', 'slot-text'); highlight(d, String(s.need), S.search); card.append(d); }
  if (s.pick) {
    const c = candOf(s, s.pick.candidate);
    const name = c?.title || s.pick.candidate;
    if (s.pick.gone) card.append(el('div', 'slot-wait', tf('chGone', {c: name})));
    else if (s.state === 'picked') card.append(el('div', 'slot-wait', tf('chWaitAgent', {c: name})));
  }
  if (s.candidates.length) {
    const mini = el('div', 'mini');
    for (const c of s.candidates) {
      const i = el('i', s.pick?.candidate === c.id ? 'picked' : s.settled === c.id ? 'settled' : '');
      const u = thumbOf(c);
      if (u) i.style.backgroundImage = cssUrl(u);
      else i.textContent = c.kind === 'audio' ? '♪' : '';
      i.title = c.title || c.id;
      mini.append(i);
    }
    card.append(mini);
  }
  card.onclick = () => openPicker(s.id);
  return card;
}

// ------------------------------------------------------------------------------------------------ picker
function openPicker(id, {seek = true} = {}) {
  const s = S.choices.find((x) => x.id === id);
  if (!s) return;
  if (S.previewing) closePreview();
  S.picker = id;
  pickerOpenedAt = performance.now();
  if (seek) { S.player?.pause(); S.player?.seek(s.t); }
  renderPicker();
  renderChoices();
  const card = document.querySelector(`.slot[data-id="${CSS.escape(id)}"]`);
  if (card && S.tab === 'choices') card.scrollIntoView({block: 'nearest'});
  drawTimeline();
}
// The picker follows the playhead. Moved (not playing) into a spot that is still to pick, it opens by itself; once the
// spot is picked it opens only on a click (its block on the lane, its card, a chip). Whichever way it opened, it closes
// when the playhead leaves the spot. Closed by hand inside a spot, it stays closed until the playhead leaves it.
const spotEnd = (s) => (s.t2 != null ? s.t2 : s.t + 3);
const inSpot = (s, now) => now >= s.t - 0.05 && now < spotEnd(s) + 0.05;
let pickerDismissed = null, pickerOpenedAt = 0;
function followPicker(now, playing) {
  if (!S.choices.length || S.previewing) return;
  const cur = S.picker && S.choices.find((x) => x.id === S.picker);
  // a seek that opened the picker may not have landed yet: give it a moment before reading "left the spot"
  if (cur && !inSpot(cur, now) && performance.now() - pickerOpenedAt > 600) { closePicker(); return; }
  if (pickerDismissed && !inSpot(pickerDismissed, now)) pickerDismissed = null;
  if (cur || playing) return;
  const s = S.choices.find((x) => x.state === 'open' && x.candidates.length > 1 && inSpot(x, now));
  if (s && pickerDismissed?.id !== s.id) openPicker(s.id, {seek: false});
}
function closePicker() {
  if (S.previewing) closePreview();
  const cur = S.picker && S.choices.find((x) => x.id === S.picker);
  if (cur && inSpot(cur, S.player?.time() ?? -1)) pickerDismissed = cur;
  S.picker = null;
  renderPicker();
  renderChoices();
  drawTimeline();
}
function stepPicker(dir) {
  const list = slotsByTime(), i = list.findIndex((x) => x.id === S.picker);
  const s = list[i + dir];
  if (s) openPicker(s.id);
}
let hoverMedia = null;
function stopHover() {
  if (!hoverMedia) return;
  hoverMedia.pause();
  hoverMedia.removeAttribute('src');
  hoverMedia.load();
  hoverMedia.remove();
  hoverMedia = null;
}
function renderPicker() {
  const box = $('picker');
  stopHover();
  const s = S.picker && S.choices.find((x) => x.id === S.picker);
  box.textContent = '';
  if (!s) { S.picker = null; box.hidden = true; return; }
  box.hidden = false;
  const list = slotsByTime(), i = list.indexOf(s);

  const head = el('div', 'pk-head');
  const prev = el('button', 'ghost', '↑');
  prev.title = t('chPrevSpot'); prev.disabled = i <= 0; prev.onclick = () => stepPicker(-1);
  const next = el('button', 'ghost', '↓');
  next.title = t('chNextSpot'); next.disabled = i >= list.length - 1; next.onclick = () => stepPicker(1);
  const strip = el('div', 'pk-strip');
  list.forEach((x, k) => {
    const b = el('button', `pk-chip st-${x.state}` + (x === s ? ' on' : ''), String(k + 1));
    b.title = `${fmt(x.t)} · ${x.label || x.id} · ${t(CH_LABEL[x.state])}`;
    b.onclick = () => openPicker(x.id);
    strip.append(b);
  });
  const left = list.filter((x) => x.state === 'open').length;
  const count = el('span', 'pk-left', left ? tf('chLeft', {n: left}) : t('chAllPicked'));
  const close = el('button', 'ghost', '✕');
  close.title = t('chPickerClose'); close.onclick = closePicker;
  head.append(prev, next, strip, count, el('span', 'pk-hint muted', t('chPickerKeys')), close);

  const info = el('div', 'pk-info');
  const tc = el('button', 'tc', s.t2 != null ? `${fmt(s.t)} – ${fmt(s.t2)}` : fmt(s.t));
  tc.onclick = () => { if (S.previewing) closePreview(); S.player?.seek(s.t); };
  info.append(tc, el('b', 'pk-label', s.label || s.id), el('span', `pill ch-${s.state}`, t(CH_LABEL[s.state])));
  const part = (k, v) => { if (!v) return; const d = el('span', 'pk-field'); d.append(el('b', null, `${t(k)}: `), String(v)); info.append(d); };
  part('chNeed', s.need);
  part('chWhy', s.why);
  if (s.current || s.placeholder) part('chNow', [s.current, s.placeholder ? `(${t('chPlaceholder')})` : ''].filter(Boolean).join(' '));
  if (s.pick) {
    const c = candOf(s, s.pick.candidate);
    const name = c?.title || s.pick.candidate;
    if (s.pick.gone) info.append(el('span', 'slot-wait', tf('chGone', {c: name})));
    else if (s.state === 'picked') info.append(el('span', 'slot-wait', tf('chWaitAgent', {c: name})));
    const un = el('button', 'ghost small', t('chUnpick'));
    un.onclick = () => pickChoice(s, null);
    info.append(un);
  }

  const cards = el('div', 'pk-cards');
  s.candidates.forEach((c, k) => cards.append(pickCard(s, c, k)));
  if (!s.candidates.length) cards.append(el('div', 'empty', t('chNone')));
  box.append(head, info, cards);
}
function pickCard(s, c, k) {
  const picked = s.pick?.candidate === c.id, settled = s.settled === c.id;
  const box = el('div', 'cand' + (picked ? ' picked' : '') + (settled ? ' settled' : ''));
  const th = el('div', 'thumb');
  const u = thumbOf(c);
  if (u) th.style.backgroundImage = cssUrl(u);
  else th.append(el('span', 'kind', c.kind === 'audio' ? '♪' : c.kind || '—'));
  if (k < 9) th.append(el('span', 'num', String(k + 1)));
  if (c.recommended) th.append(el('span', 'badge', t('chRecommended')));
  if (settled) th.append(el('span', 'state', t('chSettled')));
  if (c.previewUrl) {
    const pb = el('span', 'play', c.kind === 'image' ? '⤢' : '▶');
    th.append(pb);
    th.title = t('chPreviewInPlayer');
    th.onclick = () => openPreview(s, c);
    // a video plays muted inside its card while the pointer is over it; nothing is written
    if (c.kind === 'video') {
      th.addEventListener('mouseenter', () => {
        stopHover();
        const v = el('video');
        v.muted = true; v.loop = true; v.playsInline = true; v.preload = 'auto';
        v.src = c.previewUrl;
        if (c.start) v.addEventListener('loadedmetadata', () => { v.currentTime = c.start; }, {once: true});
        th.prepend(v);
        hoverMedia = v;
        v.play().catch(() => {});
      });
      th.addEventListener('mouseleave', () => { if (hoverMedia && hoverMedia.parentNode === th) stopHover(); });
    }
  } else th.title = t('chNoPreview');
  box.append(th);
  const body = el('div', 'body');
  const ttl = el('div', 'ttl', c.title || c.id);
  ttl.title = c.title || c.id;
  body.append(ttl);
  if (c.facts?.length) { const f = el('div', 'facts', c.facts.join(' · ')); f.title = f.textContent; body.append(f); }
  if (c.note) { const n = el('div', 'cnote', c.note); n.title = c.note; body.append(n); }
  const row = el('div', 'row');
  const pick = el('button', picked ? 'picked' : 'primary', picked ? t('chPickedBtn') : (k < 9 ? `${t('chPick')}  ${k + 1}` : t('chPick')));
  pick.onclick = () => (picked ? pickChoice(s, null) : pickChoice(s, c.id));
  row.append(pick);
  if (c.source && /^https?:\/\//.test(c.source)) {
    const a = el('a', null, `${t('chSource')} ↗`);
    a.href = c.source; a.target = '_blank'; a.rel = 'noreferrer noopener';
    row.append(a);
  }
  body.append(row);
  box.append(body);
  return box;
}
async function pickChoice(s, candidate) {
  try {
    const r = await fetch('/api/choices', {method: 'POST', body: JSON.stringify({slot: s.id, candidate}),
      headers: {'Content-Type': 'application/json', 'X-CueCut-Reviewer': 'page'}});
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.error || `${r.status}`);
    const c = candidate && candOf(s, candidate);
    toast(candidate ? tf('chPickedToast', {c: c?.title || candidate, s: s.label || s.id}) : t('chUnpickedToast'));
    if (S.previewing) closePreview();
    await loadChoices();
    await loadRound();
    return true;
  } catch (e) { toast(`${t('error')}: ${e.message}`, true); return false; }
}
// The preview covers the player: the cut pauses at the spot, the candidate plays from its in-point, and closing it
// leaves the cut where it was. Nothing is written by a preview.
function openPreview(s, c) {
  const box = $('cpreview');
  stopHover();
  S.player?.pause();
  S.player?.seek(s.t);
  box.textContent = '';
  const bar = el('div', 'cp-bar');
  bar.append(el('span', null, `${s.label || s.id} · ${c.title || c.id}`));
  const picked = s.pick?.candidate === c.id;
  if (!picked) {
    const pb = el('button', 'primary', t('chPickThis'));
    pb.onclick = () => pickChoice(s, c.id);
    bar.append(pb);
  }
  const x = el('button', 'ghost', '✕');
  x.title = t('chClose');
  x.onclick = closePreview;
  bar.append(x);
  const media = el('div', 'cp-media');
  if (c.kind === 'image') {
    const img = el('img'); img.src = c.previewUrl; img.alt = c.title || c.id; media.append(img);
  } else {
    const m = el(c.kind === 'audio' ? 'audio' : 'video');
    m.src = c.previewUrl; m.controls = true; m.autoplay = true; m.playsInline = true;
    if (c.start) m.addEventListener('loadedmetadata', () => { m.currentTime = c.start; }, {once: true});
    media.append(m);
  }
  box.append(bar, media);
  box.hidden = false;
  S.previewing = {slot: s.id, cand: c.id};
}
function closePreview() {
  const box = $('cpreview');
  for (const m of box.querySelectorAll('video, audio')) m.pause();
  box.textContent = '';
  box.hidden = true;
  S.previewing = null;
}
function showSlot(s) {
  if (S.chFilter !== 'all' && S.chFilter !== s.state) S.chFilter = 'all';
  switchTab('choices');
  openPicker(s.id, {seek: false});
}

// ------------------------------------------------------------------------------------------------ timeline
// Rows of the timeline canvas, in CSS px; .timeline's height in style.css is the last row's end plus 3.
// Notes share the ruler row: their markers sit on the time axis, over the tick labels, and need no lane of their own.
// The changed strip runs along the ruler row's foot, under the note markers.
const TL = {note: [1, 14], changed: [12, 15], wave: [15, 47], cue: [50, 60], choice: [63, 76]};
// What the agent changed after a hand-back, for the ruler: every note it answered and the reviewer has not checked yet,
// and every spot whose pick it put into the cut in the round it just returned (a pick made in an earlier round has had
// its turn to be looked at). The mark goes when the note is checked or reopened, or after the next round.
function changedSpots() {
  const out = S.notes.filter((n) => n.status === 'done').map((n) => ({t: n.t, t2: n.t2, note: n}));
  const rnd = S.round?.round || 1;
  for (const s of S.choices) {
    if (s.state === 'settled' && s.pick && s.pick.candidate === s.settled && (s.pick.round || 0) >= rnd - 1) {
      out.push({t: s.t, t2: s.t2, slot: s});
    }
  }
  return out;
}
function viewRange() {
  const d = S.player?.duration() || S.peaks?.duration || 0;
  if (!S.view || S.view[1] <= S.view[0] || S.view[1] > d + 1) S.view = [0, d];
  return S.view;
}
function xOf(s, w) { const [a, b] = viewRange(); return ((s - a) / Math.max(1e-6, b - a)) * w; }
function sOf(x, w) { const [a, b] = viewRange(); return a + (x / w) * (b - a); }

function drawTimeline() {
  const cv = $('tl'), dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth, h = cv.clientHeight;
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
    cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
  }
  const g = cv.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  const css = getComputedStyle(document.documentElement);
  const col = (n) => css.getPropertyValue(n).trim();
  const [a, b] = viewRange();
  if (b <= a) return;
  // ruler
  g.fillStyle = col('--muted'); g.font = '10px system-ui'; g.textBaseline = 'top';
  const span = b - a, steps = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600];
  const step = steps.find((s) => (s / span) * w >= 70) || 1200;
  for (let s = Math.ceil(a / step) * step; s <= b; s += step) {
    const x = xOf(s, w);
    g.fillRect(x, 0, 1, 4);
    g.fillText(fmt(s).replace(/\.0$/, ''), x + 3, 2);
  }
  // waveform
  if (S.peaks?.peaks?.length) {
    const {rate, peaks, clips} = S.peaks, [y0, y1] = TL.wave, mid = (y0 + y1) / 2, half = (y1 - y0) / 2;
    const off = S.peaks.offset || 0;  // audio_offset: the audio file starts this far into the cut
    g.fillStyle = col('--wave');
    for (let x = 0; x < w; x++) {
      const i0 = Math.floor((sOf(x, w) - off) * rate), i1 = Math.max(i0 + 1, Math.floor((sOf(x + 1, w) - off) * rate));
      let m = 0;
      for (let i = Math.max(0, i0); i < Math.min(peaks.length, i1); i++) if (peaks[i] > m) m = peaks[i];
      const hh = Math.max(0.5, (m / 255) * half);
      g.fillRect(x, mid - hh, 1, hh * 2);
    }
    g.fillStyle = col('--clip');
    for (const c of clips || []) { const x = xOf(c / rate + off, w); if (x >= 0 && x <= w) g.fillRect(x, y0, 1, y1 - y0); }
  }
  // cues coloured by pace
  const med = S.stats?.median;
  S.rows.forEach((r, i) => {
    const c = S.cues[i], x0 = xOf(c.start, w), x1 = xOf(c.end, w);
    if (x1 < 0 || x0 > w) return;
    g.fillStyle = RATE_COLORS[r.skip ? 'skip' : rateClass(r.rate, med)];
    g.globalAlpha = 0.75;
    g.fillRect(x0, TL.cue[0], Math.max(1, x1 - x0 - 1), TL.cue[1] - TL.cue[0]);
    g.globalAlpha = 1;
  });
  // notes
  for (const n of S.notes) {
    const x0 = xOf(n.t, w), x1 = n.t2 != null ? xOf(n.t2, w) : x0;
    if (x1 < -6 || x0 > w + 6) continue;
    g.fillStyle = col(`--${n.status}`) || col('--open');
    const [y0, y1] = TL.note, ym = (y0 + y1) / 2;
    if (n.t2 != null) { g.globalAlpha = 0.35; g.fillRect(x0, y0, Math.max(2, x1 - x0), y1 - y0); g.globalAlpha = 1; }
    g.beginPath(); g.moveTo(x0, y0); g.lineTo(x0 + 5, ym); g.lineTo(x0, y1); g.lineTo(x0 - 5, ym); g.fill();
  }
  // changed spots: a strip along the foot of the ruler row wherever the agent changed the cut after a hand-back,
  // drawn over the note markers so a point note's diamond does not hide it
  g.fillStyle = col('--changed');
  for (const m of changedSpots()) {
    const x0 = xOf(m.t, w), x1 = m.t2 != null ? xOf(m.t2, w) : x0;
    if (x1 < -6 || x0 > w + 6) continue;
    const [y0, y1] = TL.changed;
    if (m.t2 != null) g.fillRect(x0, y0, Math.max(4, x1 - x0), y1 - y0);
    else g.fillRect(x0 - 6, y0, 12, y1 - y0);
  }
  // choices: one block per spot, coloured by whose move it is
  $('timeline').classList.toggle('has-choices', S.choices.length > 0);
  if (S.choices.length) {
    const [y0, y1] = TL.choice;
    g.font = '10px system-ui'; g.textBaseline = 'middle';
    for (const s of S.choices) {
      const x0 = xOf(s.t, w), x1 = Math.max(x0 + 8, s.t2 != null ? xOf(s.t2, w) : x0 + 8);
      if (x1 < 0 || x0 > w) continue;
      g.fillStyle = col(`--ch-${s.state}`) || col('--open');
      g.globalAlpha = s.state === 'settled' || s.state === 'none' ? 0.55 : 0.9;
      g.fillRect(x0, y0, x1 - x0, y1 - y0);
      g.globalAlpha = 1;
      if (s.id === S.picker) { g.strokeStyle = col('--text'); g.lineWidth = 2; g.strokeRect(x0 + 1, y0 - 1, x1 - x0 - 2, y1 - y0 + 2); }
      if (x1 - x0 > 28) {
        g.save(); g.beginPath(); g.rect(x0, y0, x1 - x0, y1 - y0); g.clip();
        g.fillStyle = '#000'; g.fillText(s.label || s.id, x0 + 3, (y0 + y1) / 2 + 0.5);
        g.restore();
      }
    }
  }
  // selection and playhead
  if (S.sel) {
    g.fillStyle = col('--sel');
    g.fillRect(xOf(S.sel[0], w), 0, xOf(S.sel[1], w) - xOf(S.sel[0], w), h);
  }
  const now = S.player?.time() ?? 0;
  g.fillStyle = col('--head');
  g.fillRect(Math.round(xOf(now, w)), 0, 1.5, h);
}

// The pace strip is thin, so its numbers are in the hover tip: this cue's rate against the cut's median.
function paceOf(c) {
  const r = S.rows[S.cues.indexOf(c)];
  if (!r) return '';
  const unit = S.lang === 'zh' ? t('unitZh') : t('unitEn');
  if (r.skip) return `[${t('pace')} — ${unit}]`;
  return `[${t('pace')} ${fmtRate(r.rate)} ${unit} · ${t('median')} ${fmtRate(S.stats?.median)}]`;
}

function timelineEvents() {
  const box = $('timeline'), tip = $('tip');
  let down = null;
  const pos = (e) => { const r = box.getBoundingClientRect(); return {x: e.clientX - r.left, y: e.clientY - r.top, w: r.width}; };
  const noteNear = (x, y, w) => (y <= TL.note[1] + 3 ? S.notes.find((n) => Math.abs(xOf(n.t, w) - x) < 7) : null);
  const slotNear = (x, y, w) => (S.choices.length && y >= TL.choice[0] - 1 ? S.choices.find((s) => {
    const x0 = xOf(s.t, w), x1 = Math.max(x0 + 8, s.t2 != null ? xOf(s.t2, w) : x0 + 8);
    return x >= x0 - 2 && x <= x1 + 2;
  }) : null);
  // A changed spot of a choice, under the pointer on the ruler's foot (a changed note is found by noteNear).
  const changedNear = (x, y, w) => (y >= TL.changed[0] - 2 && y <= TL.changed[1] + 2 ? changedSpots().find((m) => {
    if (!m.slot) return false;
    const x0 = xOf(m.t, w), x1 = m.t2 != null ? xOf(m.t2, w) : x0;
    return x >= x0 - 4 && x <= x1 + 4;
  })?.slot : null);
  // A plain drag moves the playhead, as a progress bar does; Shift+drag selects a range (for a note or a loop).
  const scrub = (p) => { const d = S.player?.duration() || 0; S.player?.seek(Math.min(Math.max(0, sOf(p.x, p.w)), d)); };
  box.addEventListener('pointerdown', (e) => {
    const p = pos(e);
    down = {x: p.x, s: sOf(p.x, p.w), moved: false, range: e.shiftKey};
    box.setPointerCapture(e.pointerId);
  });
  box.addEventListener('pointermove', (e) => {
    const p = pos(e), s = sOf(p.x, p.w);
    const n = noteNear(p.x, p.y, p.w), c = cueAt(s), sl = slotNear(p.x, p.y, p.w) || (n ? null : changedNear(p.x, p.y, p.w));
    tip.style.display = 'block';
    tip.textContent = sl ? `${sl.id} · ${t(CH_LABEL[sl.state])} · ${sl.label || ''}`
      : n ? `${n.status === 'done' ? `[${t('changedMark')}] ` : ''}${n.id}: ${n.text}${n.reply ? `  → ${n.reply}` : ''}`
      : `${fmt(s)}${c ? `  ${paceOf(c)}  ${c.text}` : ''}`;
    // Place after the text is set, from the tip's real width: a tip that sticks out past
    // the page's right edge adds a horizontal scrollbar, which shrinks the player, which
    // moves the pointer, which removes the scrollbar again -- a flicker loop.
    tip.style.left = `${Math.max(0, Math.min(p.x + 10, p.w - tip.offsetWidth - 4))}px`;
    if (down && (down.moved || Math.abs(p.x - down.x) > 3)) {
      down.moved = true;
      if (down.range) {
        S.sel = [Math.min(down.s, s), Math.max(down.s, s)].map((v) => Math.max(0, v));
        updateSel();
      } else {
        scrub(p);
      }
      drawTimeline();
    }
  });
  box.addEventListener('pointerleave', () => (tip.style.display = 'none'));
  box.addEventListener('pointerup', (e) => {
    const p = pos(e);
    let noteAt = null;  // where the note bar opens, when a click or drag ended on the timeline
    const sl = down && !down.moved ? slotNear(p.x, p.y, p.w) || (noteNear(p.x, p.y, p.w) ? null : changedNear(p.x, p.y, p.w)) : null;
    if (sl) {
      S.sel = null; updateSel();
      S.player?.seek(sl.t);
      showSlot(sl);
    } else if (down && !down.moved) {
      const n = noteNear(p.x, p.y, p.w);
      S.sel = null; updateSel();
      const s = Math.min(Math.max(0, sOf(p.x, p.w)), S.player?.duration() || 0);
      S.player?.seek(n ? n.t : s);
      if (n) { switchTab('notes'); document.querySelector(`.note[data-id="${n.id}"]`)?.scrollIntoView({block: 'nearest'}); }
      else noteAt = s;
    } else if (down && down.moved) {
      noteAt = down.range ? (S.sel ? S.sel[0] : null) : Math.min(Math.max(0, sOf(p.x, p.w)), S.player?.duration() || 0);
    }
    down = null;
    drawTimeline();
    if (noteAt != null && S.autoNote) openComposer(null, noteAt);
  });
  box.addEventListener('wheel', (e) => {
    e.preventDefault();
    const d = S.player?.duration() || 0, [a, b] = viewRange(), p = pos(e);
    if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
      const shift = ((e.deltaX || e.deltaY) / p.w) * (b - a);
      const na = Math.min(Math.max(0, a + shift), Math.max(0, d - (b - a)));
      S.view = [na, na + (b - a)];
    } else {
      const at = sOf(p.x, p.w), k = e.deltaY > 0 ? 1.25 : 0.8;
      const span = Math.min(d, Math.max(2, (b - a) * k));
      let na = at - ((at - a) / (b - a)) * span;
      na = Math.min(Math.max(0, na), Math.max(0, d - span));
      S.view = [na, na + span];
    }
    drawTimeline();
  }, {passive: false});
  box.addEventListener('dblclick', () => { S.view = null; drawTimeline(); });
  new ResizeObserver(drawTimeline).observe(box);
}
function updateSel() {
  $('sel').textContent = S.sel ? `${fmt(S.sel[0])} – ${fmt(S.sel[1])} (${(S.sel[1] - S.sel[0]).toFixed(1)} s)` : '';
  if (S.tab === 'stats') renderStats();
}

// ------------------------------------------------------------------------------------------------ frame loop
let lastCue = -2, lastHere = '';
function markHere() {
  const now = S.player?.time() ?? 0;
  const here = S.notes.filter((n) => now >= n.t - 0.5 && now <= (n.t2 ?? n.t) + 1.5).map((n) => n.id).join(',');
  if (here === lastHere) return;
  lastHere = here;
  const ids = new Set(here.split(','));
  for (const c of document.querySelectorAll('.note')) c.classList.toggle('here', ids.has(c.dataset.id));
}
function tick() {
  const p = S.player;
  if (p) {
    const now = p.time(), d = p.duration();
    $('now').textContent = fmt(now);
    $('dur').textContent = fmt(d);
    $('playbtn').textContent = p.playing() ? '❚❚' : '▶';
    idleComposer(now);
    // loop the selection or the current line
    if (S.loop && p.playing()) {
      const span = S.sel || (() => { const c = cueAt(now - 0.05) || S.cues[cueIndexBefore(now)]; return c && [c.start, c.end]; })();
      if (span && now >= span[1]) p.seek(span[0]);
    }
    // keep the playhead in view while playing
    const [a, b] = viewRange();
    if (p.playing() && (now > b || now < a) && b - a < d) { const span = b - a; S.view = [Math.max(0, Math.min(now - span * 0.1, d - span)), 0]; S.view[1] = S.view[0] + span; }
    const ci = S.cues.indexOf(cueAt(now));
    if (ci !== lastCue) {
      lastCue = ci;
      $('subtitle').textContent = ci >= 0 ? S.cues[ci].text : '';
      if (p.prompter) {
        const k = ci >= 0 ? ci : cueIndexBefore(now);
        const [pv, cu, nx] = p.prompter.children;
        pv.textContent = S.cues[k - (ci >= 0 ? 1 : 0)]?.text || '';
        cu.textContent = ci >= 0 ? S.cues[ci].text : '';
        nx.textContent = S.cues[(ci >= 0 ? ci : k) + 1]?.text || '';
      }
      if (p.doc) {
        for (const r of p.doc.querySelectorAll('.dline.here')) r.classList.remove('here');
        const line = p.doc.querySelector(`.dline[data-i="${ci >= 0 ? ci : cueIndexBefore(now)}"]`);
        if (line) { line.classList.add('here'); line.scrollIntoView({block: 'nearest'}); }
      }
      for (const r of document.querySelectorAll('.cue.here')) r.classList.remove('here');
      const row = document.querySelector(`#cues .cue[data-i="${ci}"]`);
      if (row) { row.classList.add('here'); if (S.tab === 'cues' && p.playing()) row.scrollIntoView({block: 'nearest'}); }
    }
    markHere();
    followPicker(now, p.playing());
    drawTimeline();
  }
  requestAnimationFrame(tick);
}

// ------------------------------------------------------------------------------------------------ keys
// Left/Right: 1 s, with Shift 5 s. An open new note that is still empty follows the playhead.
function stepBy(e) {
  const p = S.player, d = p.duration() || 0;
  const to = Math.min(Math.max(0, p.time() + (e.key === 'ArrowLeft' ? -1 : 1) * (e.shiftKey ? 5 : 1)), d);
  p.seek(to);
  if (S.composing && !S.composing.id && !S.sel) openComposer(null, to);
}
function keys(e) {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName);
  if (typing) {
    if (e.target.closest('#composer')) {
      // The note bar opens focused after every seek, so typing goes straight into the note (an input method needs a
      // focused field). While both fields are still empty, Space and Left/Right keep driving playback; once anything
      // is typed they edit the text.
      const empty = !$('note-text').value && !$('note-suggest').value;
      const p = S.player;
      if (empty && p && !e.isComposing && !e.ctrlKey && !e.metaKey && !e.altKey) {
        if (e.key === ' ') { e.preventDefault(); p.playing() ? p.pause() : playOn(); return; }
        if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') { e.preventDefault(); stepBy(e); return; }
      }
      if (e.key === 'Escape') { e.preventDefault(); closeComposer(); }
      else if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); saveComposer(); }
    } else if (e.key === 'Escape') e.target.blur();
    return;
  }
  const p = S.player;
  if (!p) return;
  const k = e.key;
  // the picker: 1-9 picks a candidate of the open spot, Up/Down moves to the previous / next spot
  if (S.picker && !e.ctrlKey && !e.metaKey && !e.altKey) {
    const s = S.choices.find((x) => x.id === S.picker);
    if (s && /^[1-9]$/.test(k)) {
      e.preventDefault();
      const c = s.candidates[+k - 1];
      if (c && s.pick?.candidate !== c.id) pickChoice(s, c.id);
      return;
    }
    if (k === 'ArrowUp' || k === 'ArrowDown') { e.preventDefault(); stepPicker(k === 'ArrowUp' ? -1 : 1); return; }
  }
  if (k === ' ' && S.previewing) { e.preventDefault(); const m = $('cpreview').querySelector('video, audio'); if (m) (m.paused ? m.play() : m.pause()); }
  else if (k === ' ') { e.preventDefault(); p.playing() ? p.pause() : playOn(); }
  else if (k === 'n' || k === 'N') { e.preventDefault(); openComposer(); }
  else if (k === 'ArrowLeft' || k === 'ArrowRight') { e.preventDefault(); stepBy(e); }
  else if (k === '[' || k === ']') {
    // [ jumps to the start of the current line, or to the previous one when already at a start; ] to the next line
    const now = p.time();
    const c = k === '[' ? [...S.cues].reverse().find((x) => x.start < now - 0.3) : S.cues.find((x) => x.start > now + 0.01);
    if (c) p.seek(c.start + 0.001);
  } else if (k === 'l' || k === 'L') { S.loop = !S.loop; $('loopbtn').classList.toggle('on', S.loop); }
  else if (k === '/') { e.preventDefault(); $('search').focus(); }
  else if (k === '?') $('help').showModal();
  else if (k === 'Escape') { if (S.previewing) closePreview(); else if (S.picker) closePicker(); else { S.sel = null; updateSel(); drawTimeline(); } }
}

// ------------------------------------------------------------------------------------------------ static text
function applyText() {
  document.documentElement.lang = uiLang() === 'zh' ? 'zh-CN' : 'en';
  for (const e of document.querySelectorAll('[data-t]')) e.textContent = t(e.dataset.t);
  $('search').placeholder = t('search');
  $('langbtn').textContent = t('lang');
  const tb = $('helptable');
  tb.textContent = '';
  for (const [key, what] of t('helpBody')) { const tr = el('tr'); tr.append(el('td', null, key), el('td', null, what)); tb.append(tr); }
  if (S.cfg) { renderNotes(); renderChoices(); renderCues(); renderStats(); renderRound(); }
}

// ------------------------------------------------------------------------------------------------ start
async function main() {
  applyText();
  S.cfg = await api('/api/config');
  defaultLang(S.cfg.uiLang);
  applyText();
  S.state = await api('/api/state');
  document.title = `${S.cfg.title} · CueCut`;
  $('title').textContent = S.cfg.title;
  $('medianame').textContent = S.cfg.mediaName || (S.cfg.mode === 'text' ? S.cfg.cues || 'text' : 'remotion');
  await mountPlayer();
  await Promise.all([loadCues(), loadPeaks(), loadNotes(), loadChoices(), loadRound()]);
  renderChoices();
  renderBrief();
  if (S.cfg.brief?.length && !S.notes.length) switchTab('brief');  // a first look starts from the background
  timelineEvents();
  // One round action at a time. The button gives up focus first: a confirm dialog answered with Space leaves the
  // key-up to the page, and a focused button takes that key-up as a second click, which asked again.
  let acting = false;
  const once = (fn) => async (e) => {
    e.currentTarget.blur();
    if (acting) return;
    acting = true;
    try { await fn(); } finally { setTimeout(() => { acting = false; }, 300); }
  };
  $('handback').onclick = once(() => roundAction('handback', 'handedToast'));
  $('approve').onclick = once(() => (confirm(t('confirmApprove')) ? roundAction('approve', 'approvedToast') : null));
  $('reopen').onclick = once(() => roundAction('reopen', 'reopenedToast'));
  $('playbtn').onclick = () => (S.player?.playing() ? S.player.pause() : playOn());
  $('speed').onchange = () => S.player?.setRate(+$('speed').value);
  $('loopbtn').onclick = () => { S.loop = !S.loop; $('loopbtn').classList.toggle('on', S.loop); };
  $('autonote').classList.toggle('on', S.autoNote);
  $('autonote').onclick = () => {
    S.autoNote = !S.autoNote;
    $('autonote').classList.toggle('on', S.autoNote);
    try { localStorage.setItem('cuecut-autonote', S.autoNote ? '1' : '0'); } catch { /* storage blocked */ }
  };
  $('note-text').addEventListener('input', growNote);
  $('note-text').addEventListener('focus', () => { if (!S.composing) openComposer(); });
  $('langbtn').onclick = () => { toggleLang(); applyText(); };
  $('helpbtn').onclick = () => $('help').showModal();
  $('composer').onsubmit = (e) => { e.preventDefault(); saveComposer(); };
  $('note-cancel').onclick = closeComposer;
  for (const b of $('tabs').children) b.onclick = () => switchTab(b.dataset.tab);
  $('search').addEventListener('input', () => { S.search = $('search').value.trim().toLowerCase(); renderNotes(); renderChoices(); renderCues(); });
  $('search').addEventListener('keydown', (e) => {
    if (e.key !== 'Enter') return;
    const c = S.cues.find((x) => matches(x.text)) || S.notes.find((n) => matches(n.text));
    if (c) S.player?.seek((c.start ?? c.t) + 0.001);
  });
  document.addEventListener('keydown', keys);
  // Never play in the background: pause when the window loses focus or the tab is hidden; never resume by itself.
  const away = () => { if (S.player?.playing()) { S.player.pause(); toast(t('paused')); } };
  window.addEventListener('blur', away);
  document.addEventListener('visibilitychange', () => document.hidden && away());
  requestAnimationFrame(tick);
  setTimeout(poll, 1500);
}
main().catch((e) => toast(`${t('error')}: ${e.message}`, true));
