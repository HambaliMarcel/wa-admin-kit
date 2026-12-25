'use strict';
// The leads page. Every text from a chat is put on the page as text, never as HTML.
const $ = id => document.getElementById(id);
const phone = matchMedia('(max-width: 800px)');
const STAGE = { cold: 'Cold', warm: 'Warm', hot: 'Hot' };
const HEAT = { cold: 1, warm: 2, hot: 3 };
const CLOSED = { won: 'jadi', lost: 'batal', blocked: 'diblokir' };
const DAY = 86400000;

let D = null;                                    // the last answer of /api/leads
let view = 'chat', jid = null, chat = null;      // the page, the open chat and its messages
let filter = 'all', found = null;                // the list: which chats, or what a search found
let first = '', pick = { start: '', end: '' }, bookFor = null, clash = [];     // the booking calendar
let period = 30, stats = null;
try { filter = localStorage.getItem('filter') || 'all'; } catch { /* private window */ }

// --- small helpers ---------------------------------------------------------------------------------------
/** h('button.btn', { type: 'button', onclick: f }, 'Simpan') builds an element. `vars` sets CSS variables. */
function h(spec, props, ...kids) {
  const [tag, ...classes] = spec.split('.');
  const el = document.createElement(tag);
  if (classes.length) el.className = classes.join(' ');
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith('on')) el.addEventListener(key.slice(2), value);
    else if (key === 'vars') for (const [name, v] of Object.entries(value)) el.style.setProperty(name, v);
    else el.setAttribute(key, value === true ? '' : value);
  }
  el.append(...kids.flat().filter(k => k !== null && k !== undefined && k !== false));
  return el;
}
function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', '#i-' + name);
  svg.append(use);
  return svg;
}

const number = n => new Intl.NumberFormat('id-ID').format(n);
const rupiah = n => 'Rp' + number(n);
const clock = ts => new Date(ts * 1000).toLocaleTimeString('id-ID', { hour: '2-digit', minute: '2-digit' });
const dayOf = ts => new Date(ts * 1000).toLocaleDateString('id-ID', { weekday: 'short', day: 'numeric', month: 'short' });
const isToday = ts => new Date(ts * 1000).toDateString() === new Date().toDateString();
const when = ts => !ts ? '' : isToday(ts) ? clock(ts) : dayOf(ts);
function span(seconds) {                          // 42 detik, 5 menit, 2 jam, 3 hari
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} detik`;
  if (s < 3600) return `${Math.round(s / 60)} menit`;
  if (s < 86400) return `${Math.round(s / 3600)} jam`;
  return `${Math.round(s / 86400)} hari`;
}
const ago = ts => { const s = Date.now() / 1000 - ts; return s < 60 ? 'baru aja' : span(s) + ' lalu'; };

// booking dates are plain 'YYYY-MM-DD', counted in UTC so that no time zone moves them
const utc = s => new Date(s + 'T00:00:00Z');
const plus = (s, n) => new Date(+utc(s) + n * DAY).toISOString().slice(0, 10);
const nightsIn = (start, end) => Math.round((utc(end) - utc(start)) / DAY);
const dateText = (s, options = { day: 'numeric', month: 'short' }) => utc(s).toLocaleDateString('id-ID', { ...options, timeZone: 'UTC' });
const stay = b => `${dateText(b.start)} sampai ${dateText(b.end)}`;

const nameOf = l => l.name || (l.phone ? '+' + l.phone : 'Tanpa nama');
const closed = l => l.status in CLOSED;
const waits = l => l.waiting && !closed(l);

async function api(path, body) {
  const r = await fetch(path, body
    ? { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-WA-Admin': '1' }, body: JSON.stringify(body) }
    : { cache: 'no-store' });
  if (r.status === 401) location.reload();        // the login ran out: show the form again
  if (!r.ok) throw new Error(`server menjawab ${r.status}`);
  return r.json();
}

let toastTimer;
function toast(text, bad = false) {
  $('toast').textContent = text;
  $('toast').className = 'toast show' + (bad ? ' bad' : '');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $('toast').classList.remove('show'), bad ? 6000 : 2600);
}

/** Run a button's job once at a time, with a spinner on the button and the reason when it fails. */
async function busy(button, job) {
  if (button.getAttribute('aria-busy') === 'true') return;
  button.setAttribute('aria-busy', 'true');
  try {
    await job();
  } catch (e) {
    toast('Gagal: ' + e.message, true);
  } finally {
    button.removeAttribute('aria-busy');
  }
}

/** A button that asks once more in place before it does something that hurts. */
function sure(button, question, job) {
  if (button.dataset.sure) {
    delete button.dataset.sure;
    busy(button, job);
    return;
  }
  const before = [...button.childNodes];
  button.dataset.sure = '1';
  button.replaceChildren(question);
  setTimeout(() => {
    if (!button.dataset.sure) return;
    delete button.dataset.sure;
    button.replaceChildren(...before);
  }, 4000);
}

/** Mark one button of a segmented control; the light behind it glides there. */
function press(seg, value) {
  if (value !== undefined) for (const b of seg.children) b.setAttribute('aria-pressed', b.dataset.v === String(value));
  const on = seg.querySelector('[aria-pressed="true"]');
  seg.style.setProperty('--x', (on ? on.offsetLeft : 0) + 'px');
  seg.style.setProperty('--w', (on ? on.offsetWidth : 0) + 'px');
}
const segWatch = new ResizeObserver(entries => entries.forEach(e => press(e.target)));
document.querySelectorAll('.seg').forEach(s => segWatch.observe(s));
function onSeg(id, job) {
  $(id).addEventListener('click', e => { const b = e.target.closest('button'); if (b) job(b.dataset.v, b); });
}

// --- loading and moving between pages --------------------------------------------------------------------
async function load() {
  D = await api('/api/leads');
  $('offline').hidden = true;
  await render();
}

function route() {
  const hash = location.hash.slice(1), lead = new URLSearchParams(hash).get('lead');
  view = !lead && ['booking', 'angka', 'admin'].includes(hash) ? hash : 'chat';
  if (lead) jid = lead;
  else if (view === 'chat' && phone.matches) jid = null;
  document.body.classList.remove('details');
  if (D) render().catch(lost);
}

async function render() {
  document.body.dataset.view = view;
  for (const v of ['chat', 'booking', 'angka', 'admin']) $('v-' + v).hidden = v !== view;
  document.querySelectorAll('.tabs a').forEach(a => a.dataset.view === view ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  drawTop();
  if (view === 'chat') { drawList(); await drawChat(); }
  if (view === 'booking') drawBooking();
  if (view === 'angka') await drawStats();
  if (view === 'admin') drawAdmin();
}

function drawTop() {
  const n = D.leads.filter(waits).length, brand = D.unit.brand || 'Leads';
  $('brand').textContent = brand;
  document.title = (n ? `(${n}) ` : '') + brand;
  $('waiting').hidden = !n;
  $('waiting').textContent = n;
  document.body.dataset.waiting = n ? 'yes' : 'no';
  $('lamp').hidden = false;
  $('lamp').dataset.on = D.settings.bot_on ? 'yes' : 'no';
  $('lamp').textContent = D.settings.bot_on ? 'Admin nyala' : 'Admin mati';
}

// --- the list --------------------------------------------------------------------------------------------
const FILTERS = { all: () => true, waiting: waits, closed, hot: l => !closed(l) && l.stage === 'hot',
  warm: l => !closed(l) && l.stage === 'warm', cold: l => !closed(l) && l.stage === 'cold' };
if (!(filter in FILTERS)) filter = 'all';

function drawList() {
  for (const b of $('filter').children) {
    if (b.dataset.v in STAGE) b.replaceChildren(b.firstChild.textContent, h('b', null, D.leads.filter(FILTERS[b.dataset.v]).length));
  }
  press($('filter'), filter);
  $('filter').parentNode.hidden = !!found;
  const leads = found || D.leads.filter(FILTERS[filter]);
  $('rows').replaceChildren(...(leads.length ? leads.map(row) : [emptyList()]));
}

function emptyList() {
  if (found) return h('li.none', null, 'Nggak ada chat yang cocok.');
  if (D.leads.length) return h('li.none', null, filter === 'waiting' ? 'Semua udah dibalas.' : 'Kosong.');
  return h('li.none', null, `Belum ada yang chat. Begitu ada yang chat ke ${D.unit.bot}, muncul di sini.`);
}

function heat(l) {
  const word = closed(l) ? CLOSED[l.status] : STAGE[l.stage];
  return h('span.heat', { 'data-stage': closed(l) ? l.status : l.stage, title: word, role: 'img', 'aria-label': word },
    ...[1, 2, 3].map(i => h('i', { class: !closed(l) && i <= HEAT[l.stage] ? 'on' : null })));
}

function row(l) {
  const by = { admin: 'Admin: ', owner: 'Kamu: ', 'follow-up': 'Admin: ' }[l.last_role || l.role] || '';
  const text = found ? marked(l.snippet, $('q').value.trim()) : [by + (l.last_text || '')];
  const wait = !found && waits(l);
  return h('li', null, h('button.row', { type: 'button', 'data-jid': l.jid, 'aria-current': l.jid === jid ? 'true' : null,
    class: 'row' + (wait ? ' waits' : ''), onclick: () => open(l.jid) },
    heat(l),
    h('span.who', null, nameOf(l)),
    h('time', null, wait ? 'nunggu ' + span(Date.now() / 1000 - l.last_in_ts) : when(found ? l.ts : l.last_in_ts || l.first_ts)),
    h('span.last', null, ...text),
    closed(l) || l.status === 'paused' ? h('span.tag', null, closed(l) ? CLOSED[l.status] : 'kamu') : null));
}

/** The text with every match of `q` in a <mark>. */
function marked(text, q) {
  const out = [], low = text.toLowerCase(), find = q.toLowerCase();
  let from = 0, at;
  while (find && (at = low.indexOf(find, from)) >= 0) {
    out.push(text.slice(from, at), h('mark', null, text.slice(at, at + find.length)));
    from = at + find.length;
  }
  return [...out, text.slice(from)];
}

onSeg('filter', v => {
  filter = v;
  try { localStorage.setItem('filter', v); } catch { /* private window */ }
  drawList();
});

let searchTimer;
$('q').addEventListener('input', () => {
  clearTimeout(searchTimer);
  const q = $('q').value.trim();
  if (q.length < 2) { found = null; drawList(); return; }
  searchTimer = setTimeout(async () => {
    try {
      const r = await api('/api/leads/search?q=' + encodeURIComponent(q));
      if (q === $('q').value.trim()) { found = r.results; drawList(); }
    } catch (e) { toast('Gagal nyari: ' + e.message, true); }
  }, 180);
});
document.addEventListener('keydown', e => {
  const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName);
  if (e.key === '/' && !typing && view === 'chat') { e.preventDefault(); $('q').focus(); }
  if (e.key === 'Escape' && document.activeElement === $('q')) { $('q').value = ''; $('q').dispatchEvent(new Event('input')); }
  const at = document.activeElement.closest?.('.row');
  if (at && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
    e.preventDefault();
    const next = at.parentNode[e.key === 'ArrowDown' ? 'nextElementSibling' : 'previousElementSibling'];
    next?.querySelector('.row')?.focus();
  }
});

function open(id) {
  const hash = '#lead=' + encodeURIComponent(id);
  if (phone.matches) { location.hash = hash; return; }     // so that the phone's back button closes the chat
  history.replaceState(null, '', hash);
  route();
}

// --- the open chat ---------------------------------------------------------------------------------------
async function drawChat() {
  const l = D.leads.find(x => x.jid === jid);
  document.body.classList.toggle('open', !!l);
  $('talk').hidden = $('side').hidden = !l;
  $('noTalk').hidden = !!l;
  if (!l) return;
  document.querySelectorAll('.row').forEach(b => b.dataset.jid === jid ? b.setAttribute('aria-current', 'true') : b.removeAttribute('aria-current'));
  $('name').textContent = nameOf(l);
  $('sub').replaceChildren(...[l.phone && l.name ? h('a', { href: 'https://wa.me/' + l.phone, target: '_blank', rel: 'noopener' }, '+' + l.phone) : null,
    closed(l) ? h('span', null, CLOSED[l.status]) : null, `chat pertama ${when(l.first_ts)}`].filter(Boolean));
  $('who').hidden = $('mark').hidden = closed(l);
  $('reopen').hidden = !closed(l);
  press($('who'), l.status);
  $('takeRow').hidden = l.status !== 'active';
  drawSide(l);
  const wanted = jid, fresh = !chat || chat.jid !== jid;
  if (fresh || chat.rev !== D.rev) {
    const data = await api('/api/leads/lead?jid=' + encodeURIComponent(wanted));
    if (jid !== wanted) return;                   // another chat was opened meanwhile
    chat = { ...data, jid: wanted, rev: D.rev };
    drawMessages(l, fresh);
  }
}

function drawMessages(l, fresh) {
  const box = $('msgs'), atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  const events = [
    ...chat.msgs,
    ...chat.trail.filter(t => !t.what.startsWith('kirim pesan')).map(t => ({ ts: t.ts, line: did(t) })),
    ...chat.sent.filter(s => !s.ok).map(s => ({ ts: s.ts, line: 'Pesan gagal terkirim ke WhatsApp', bad: true })),
  ].sort((a, b) => a.ts - b.ts);
  const out = [];
  let day = '', last = null;
  for (const e of events) {
    if (dayOf(e.ts) !== day) { day = dayOf(e.ts); out.push(h('p.day', null, day)); last = null; }
    if (e.line) { out.push(h('p.line', { class: 'line' + (e.bad ? ' bad' : '') }, `${clock(e.ts)} ${e.line}`)); last = null; continue; }
    if (!last || last.role !== e.role || e.ts - last.ts > 600)
      out.push(h('p.by', { 'data-role': e.role }, h('b', null, speaker(e.role, l)), clock(e.ts)));
    // an admin reply is stored as one text but reaches WhatsApp as one bubble per paragraph
    for (const part of e.role === 'admin' ? e.text.split(/\n\s*\n/) : [e.text])
      if (part.trim()) out.push(h('div.msg', { 'data-role': e.role }, ...rich(part.trim())));
    last = e;
  }
  box.replaceChildren(...(out.length ? out : [h('p.line', null, 'Belum ada pesan.')]));
  if (fresh || atEnd) box.scrollTop = box.scrollHeight;
}

/** An entry of the activity log; only a person's own actions name who did it. */
const did = t => ({ Pemilik: 'Kamu: ', guard: 'Penjaga: ' }[t.who] || '') + t.what;
const speaker = (role, l) => ({ admin: 'Admin', owner: 'Kamu', 'follow-up': 'Admin, follow-up' }[role]
  || nameOf(l) + (role === 'ignored' ? ', diabaikan' : ''));

/** WhatsApp's *bold* and web addresses; everything else stays plain text. */
function rich(text) {
  return text.split(/(https?:\/\/[^\s<>"]*[^\s<>".,;:!?)]|(?<![\w*])\*[^\s*](?:[^*\n]*[^\s*])?\*(?![\w*]))/).map((part, i) => i % 2 === 0 ? part
    : part[0] === '*' ? h('strong', null, part.slice(1, -1))
      : h('a', { href: part, target: '_blank', rel: 'noopener noreferrer' }, part));
}

const patch = async body => { await api('/api/leads/lead', { jid, ...body }); await load(); };
onSeg('who', (v, b) => busy(b, () => patch({ status: v })));
onSeg('stage', (v, b) => busy(b, () => patch({ stage: v })));
$('reopen').addEventListener('click', e => busy(e.currentTarget, () => patch({ status: 'active' })));
$('back').addEventListener('click', () => { history.length > 1 ? history.back() : (location.hash = 'chat'); });
$('info').addEventListener('click', () => { document.body.classList.add('details'); $('sideClose').focus(); });
$('sideClose').addEventListener('click', () => { document.body.classList.remove('details'); $('info').focus(); });

$('mark').addEventListener('click', () => {
  const menu = $('menu'), at = $('mark').getBoundingClientRect();
  menu.togglePopover();
  if (!menu.matches(':popover-open')) return;
  menu.style.setProperty('--top', at.bottom + 6 + 'px');
  menu.style.setProperty('--right', Math.max(8, innerWidth - at.right) + 'px');
  menu.querySelector('button').focus();
});
$('menu').addEventListener('toggle', e => $('mark').setAttribute('aria-expanded', e.newState === 'open'));
$('menu').addEventListener('click', e => {
  const b = e.target.closest('button');
  if (!b) return;
  $('menu').hidePopover();
  busy($('mark'), () => patch({ status: b.dataset.v }));
});
$('menu').addEventListener('keydown', e => {
  const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
  if (!step) return;
  e.preventDefault();
  const items = [...$('menu').children];
  items[(items.indexOf(document.activeElement) + step + items.length) % items.length].focus();
});

const msg = $('msg');
const fit = () => { msg.style.height = 'auto'; msg.style.height = Math.min(160, msg.scrollHeight) + 'px'; };
msg.addEventListener('input', fit);
msg.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !phone.matches) { e.preventDefault(); $('compose').requestSubmit(); }
});
$('compose').addEventListener('submit', e => {
  e.preventDefault();
  const text = msg.value.trim(), to = jid;
  if (!text) return;
  busy($('send'), async () => {
    $('sendNote').textContent = '';
    const r = await api('/api/leads/send', { jid: to, text });
    if (!r.ok) { $('sendNote').textContent = `Nggak terkirim: ${r.error || 'WhatsApp nggak menjawab'}. Pesannya masih di sini.`; return; }
    msg.value = '';
    fit();
    if ($('take').checked && !$('takeRow').hidden) await api('/api/leads/lead', { jid: to, status: 'paused' });
    await load();
  });
});

// --- what is known about the open chat -------------------------------------------------------------------
function drawSide(l) {
  press($('stage'), l.stage);
  $('stageLabel').textContent = l.stage_lock ? 'Tahap, kamu yang tentuin' : 'Tahap, dinilai admin';
  const i = l.info || {};
  const deal = Object.entries(D.deal_fields || {}).filter(([key]) => i[key]).map(([key, label]) => [label, i[key]]);
  const facts = [['Butuh', i.needs], ['Durasi', i.duration], ['Masuk', i.move_in], ['Orang', i.people], ['Survei', i.survey],
    ['Nego', i.price_talk], ['Langkah', i.next_step], ['Tau dari', i.source],
    ['Follow-up', l.followup_ts ? when(l.followup_ts) : ''],
    ['Teguran', l.strikes ? `${l.strikes} kali, ${l.flag_reason || 'nggak sopan'}` : ''],
    ['Blokir', l.status === 'blocked' ? (l.blocked_until ? `sampai ${when(l.blocked_until)} ${clock(l.blocked_until)}` : 'manual') : ''],
    ...D.bookings.filter(b => b.jid === l.jid).map(b => ['Booking', stay(b)])].filter(f => f[1]);
  $('facts').replaceChildren(h('p.sum', null, l.summary || 'Belum dinilai. Admin nilai setelah chatnya sepi sebentar.'),
    ...(deal.length ? [h('dl.deal', null, h('dt.title', null, 'Siap deal'), ...pairs(deal))] : []), h('dl.facts', null, ...pairs(facts)));
  for (const [id, value] of [['instr', l.instruction || ''], ['note', l.note || '']]) {
    const el = $(id), other = el.dataset.jid !== l.jid;
    if (other || el.value === el.dataset.saved) el.value = value;      // never wipe what someone is typing
    el.dataset.jid = l.jid;
    el.dataset.saved = value;
  }
  dirty();
}
const pairs = list => list.flatMap(([k, v]) => [h('dt', null, k), h('dd', null, String(v))]);
const dirty = () => { $('noteSave').hidden = $('instr').value === $('instr').dataset.saved && $('note').value === $('note').dataset.saved; };
$('noteForm').addEventListener('input', dirty);
$('noteForm').addEventListener('submit', e => {
  e.preventDefault();
  busy($('noteSave'), async () => {
    for (const id of ['instr', 'note']) $(id).value = $(id).value.trim();
    await api('/api/leads/lead', { jid: $('instr').dataset.jid, instruction: $('instr').value, note: $('note').value });
    for (const id of ['instr', 'note']) $(id).dataset.saved = $(id).value;
    toast('Tersimpan');
    await load();
  });
});
$('toBooking').addEventListener('click', () => {
  const l = D.leads.find(x => x.jid === jid);
  bookFor = { jid, name: nameOf(l) };
  $('bSource').value = 'chat WA';
  location.hash = 'booking';
});

// --- bookings --------------------------------------------------------------------------------------------
const monthStart = s => s.slice(0, 8) + '01';
function monthPlus(s, n) {
  const d = utc(monthStart(s));
  d.setUTCMonth(d.getUTCMonth() + n);
  return d.toISOString().slice(0, 10);
}

function drawBooking() {
  first ||= monthStart(D.today);
  const last = monthPlus(first, 2), my = { month: 'long', year: 'numeric' };
  $('span').textContent = `${dateText(first, first.slice(0, 4) === last.slice(0, 4) ? { month: 'long' } : my)} sampai ${dateText(last, my)}`;
  $('calBack').disabled = first <= monthPlus(D.today, -1);
  $('calNext').disabled = first >= monthPlus(D.today, 12);
  $('months').replaceChildren(...[0, 1, 2].map(n => monthOf(monthPlus(first, n))));
  $('bookFor').hidden = !bookFor;
  if (bookFor) $('bookFor').replaceChildren('Buat ' + bookFor.name,
    h('button.icon', { type: 'button', 'aria-label': 'Lepas dari chat ini', onclick: () => { bookFor = null; drawBooking(); } }, icon('close')));
  $('bStart').value = pick.start;
  $('bEnd').value = pick.end;
  $('bookSave').textContent = pick.start && pick.end > pick.start ? `Catat ${nightsIn(pick.start, pick.end)} malam` : 'Catat';
  const ahead = D.bookings.filter(b => b.end > D.today);
  $('stays').replaceChildren(...(ahead.length ? ahead.map(stayRow) : [h('li.none', null, 'Belum ada. Catat juga yang dari luar WhatsApp, biar admin nggak nawarin tanggal yang udah keisi.')]));
  drawFeeds();
}

function monthOf(month) {
  const cells = [], lead = (utc(month).getUTCDay() + 6) % 7, end = monthPlus(month, 1);
  for (let i = 0; i < lead; i++) cells.push(h('span'));
  for (let d = month; d < end; d = plus(d, 1)) cells.push(dayCell(d));
  return h('div.month', null, h('h3', null, dateText(month, { month: 'long' })),
    h('div.week', { 'aria-hidden': 'true' }, ...['S', 'S', 'R', 'K', 'J', 'S', 'M'].map(x => h('span', null, x))), h('div.days', null, ...cells));
}

/** One day: the bar under the number starts in the middle on check-in day and stops in the middle on check-out day. */
function dayCell(d) {
  const night = x => D.bookings.find(b => b.start <= x && x < b.end);
  const before = night(plus(d, -1)), after = night(d);
  const half = (side, b) => h('i', { class: `${side} ${b.synced ? 'synced' : 'own'}${clash.includes(b.id) ? ' clash' : ''}` });
  const bars = before && before === after ? [half('full', after)] : [before && half('am', before), after && half('pm', after)];
  const { start, end } = pick;
  if (start && start === d) bars.push(h('i.pm.pick'));
  if (start && end && d > start && d < end) bars.push(h('i.full.pick'));
  if (start && end && end === d) bars.push(h('i.am.pick'));
  const words = [before && before !== after ? `check-out ${before.source}` : '', after && before !== after ? `check-in ${after.source}` : '',
    after && before === after ? after.source : ''].filter(Boolean).join(', ');
  return h('button', { type: 'button', tabindex: -1, class: d < D.today ? 'past' : d === D.today ? 'today' : null, title: words || null,
    'aria-label': dateText(d, { day: 'numeric', month: 'long' }) + (words ? ', ' + words : ''), onclick: () => choose(d) }, String(+d.slice(8)), ...bars);
}

function choose(d) {
  if (!pick.start || pick.end || d <= pick.start) pick = { start: d, end: '' };
  else pick.end = d;
  bookError('');
  drawBooking();
}

function stayRow(b) {
  const l = D.leads.find(x => x.jid === b.jid), n = nightsIn(b.start, b.end);
  const remove = async () => {
    const r = await api('/api/leads/booking', { action: 'delete', id: b.id });
    if (!r.ok) throw new Error(r.error);
    toast('Booking dihapus');
    await load();
  };
  return h('li', null, h('b', null, stay(b)), h('span', null, `${n} malam`),
    h('span.from', null, b.source, b.name ? [', ', l ? h('a', { href: '#lead=' + encodeURIComponent(l.jid) }, b.name) : b.name] : null, b.note ? `, ${b.note}` : null),
    b.synced ? null : h('button.btn.small', { type: 'button', 'aria-label': `Hapus booking ${stay(b)}`, onclick: e => sure(e.currentTarget, 'Yakin hapus?', remove) }, 'Hapus'));
}

function drawFeeds() {
  const address = location.origin + D.feed;
  $('feeds').replaceChildren(
    ...D.calendars.map(c => h('div.feed', { 'data-state': c.error ? (c.last_ok === c.last_try ? 'warn' : 'bad') : c.last_ok ? 'ok' : 'new' },
      h('b', null, c.name),
      h('span', null, c.last_ok ? `${c.bookings} booking, dibaca ${ago(c.last_ok)}` : 'Belum pernah kebaca'),
      c.error ? h('p', null, c.error) : null)),
    h('p', null, D.calendars.length ? 'Biar tanggal yang kamu catat ketutup juga di sana, tempel alamat ini di menu impor kalendernya.'
      : 'Isi calendars di business.yaml, booking dari Airbnb atau Booking.com masuk sendiri tiap 30 menit. Arah sebaliknya pakai alamat ini.'),
    h('div.copy', null, h('code', null, address), h('button.btn.small', { type: 'button', onclick: async () => {
      try { await navigator.clipboard.writeText(address); toast('Alamat disalin'); } catch { toast('Nggak bisa nyalin, blok alamatnya terus salin manual', true); }
    } }, 'Salin')),
    location.protocol === 'https:' ? null : h('p.hint', null, 'Airbnb cuma bisa baca alamat ini kalau kebuka di internet lewat https. Caranya ada di SETUP.md.'));
}

function bookError(text) { $('bookError').hidden = !text; $('bookError').textContent = text; if (!text) clash = []; }
for (const id of ['bStart', 'bEnd']) $(id).addEventListener('change', () => {
  pick = { start: $('bStart').value, end: $('bEnd').value };
  bookError('');
  if (pick.start) first = pick.start >= first && pick.start < monthPlus(first, 3) ? first : monthStart(pick.start);
  drawBooking();
});
$('calBack').addEventListener('click', () => { first = monthPlus(first, -1); drawBooking(); });
$('calNext').addEventListener('click', () => { first = monthPlus(first, 1); drawBooking(); });
$('bookForm').addEventListener('submit', e => {
  e.preventDefault();
  if (pick.end <= pick.start) { bookError('Check-out harus setelah check-in.'); return; }
  busy($('bookSave'), async () => {
    const r = await api('/api/leads/booking', { action: 'add', ...pick, source: $('bSource').value, note: $('bNote').value.trim(),
      name: bookFor?.name || '', jid: bookFor?.jid || null });
    if (!r.ok) { bookError(r.error); clash = (r.clash || []).map(b => b.id); drawBooking(); return; }
    toast('Booking dicatat');
    pick = { start: '', end: '' };
    bookFor = null;
    $('bNote').value = '';
    bookError('');
    await load();
  });
});

// --- numbers ---------------------------------------------------------------------------------------------
async function drawStats() {
  press($('period'), period);
  $('csv').href = `/api/leads/export.csv?days=${period}`;
  const key = `${period}/${D.rev}`;
  if (stats?.key === key) return;
  const data = await api('/api/leads/stats?days=' + period);
  stats = { key };
  const f = data.funnel, steps = [['new', 'Chat masuk'], ['warm', 'Warm'], ['hot', 'Hot'], ['deal', 'Siap deal'], ['won', 'Jadi']];
  $('funnel').replaceChildren(...steps.map(([k, label], i) => {
    const from = i ? data.conversion[`${steps[i - 1][0]}_to_${k}`] : null;
    return h('li', { vars: { '--v': f.new ? f[k] / f.new : 0, '--i': i } }, h('span', null, label), h('i'), h('b', null, number(f[k])),
      h('small', null, from === null ? (i ? 'belum ada' : `sejak ${dateText(data.from)}`) : `${Math.round(from * 100)}% dari ${steps[i - 1][1].toLowerCase()}`));
  }));
  drawColumns(data.new_per_day);
  const c = data.cost_idr;
  $('numbers').replaceChildren(...pairs([
    ['Biasanya dibalas dalam', data.first_reply_median_s === null ? 'belum ada' : span(data.first_reply_median_s)],
    ['Biaya AI', rupiah(c.total)], ['Biaya AI per chat', c.per_lead === null ? 'belum ada' : rupiah(c.per_lead)],
    ['Biaya AI per deal', c.per_won === null ? 'belum ada' : rupiah(c.per_won)]]));
  $('nights').replaceChildren(...data.nights_booked.map((m, i) => h('li', { vars: { '--v': m.nights / m.days, '--i': i } },
    h('span', null, dateText(m.month + '-01', { month: 'long' })), h('i'), h('b', null, number(m.nights)), h('small', null, `dari ${m.days} malam`))));
}

function drawColumns(days) {
  const top = Math.max(1, ...days.map(d => d.leads)), peak = days.findLast(d => d.leads === top);
  $('cols').replaceChildren(...days.map(d => h('span', { vars: { '--v': d.leads / top }, 'data-tip': `${dateText(d.date, { weekday: 'short', day: 'numeric', month: 'short' })}: ${number(d.leads)} chat baru` },
    d === peak && d.leads ? h('b', null, number(d.leads)) : null, h('i'))));
  $('cols').dataset.from = dateText(days[0].date);
  $('cols').dataset.to = dateText(days.at(-1).date);
  $('colTable').tBodies[0].replaceChildren(...days.filter(d => d.leads).reverse().map(d => h('tr', null, h('td', null, dateText(d.date, { weekday: 'short', day: 'numeric', month: 'short' })), h('td', null, number(d.leads)))));
}
$('cols').addEventListener('pointermove', e => {
  const col = e.target.closest('[data-tip]');
  $('tip').hidden = !col;
  if (!col) return;
  const at = col.getBoundingClientRect();
  $('tip').textContent = col.dataset.tip;
  $('tip').style.setProperty('--left', Math.min(Math.max(at.left + at.width / 2, 90), innerWidth - 90) + 'px');
  $('tip').style.setProperty('--top', at.top - 8 + 'px');
});
$('cols').addEventListener('pointerleave', () => { $('tip').hidden = true; });
onSeg('period', v => { period = +v; drawStats().catch(lost); });

// --- the admin itself ------------------------------------------------------------------------------------
function drawAdmin() {
  const on = D.settings.bot_on, u = D.unit;
  $('powerTitle').textContent = on ? `${u.admin} lagi jaga` : `${u.admin} dimatiin`;
  $('powerText').textContent = on ? `Semua yang chat ke ${u.bot} dibalas sendiri.` : `Yang chat ke ${u.bot} nggak dibalas sampai dinyalain lagi.`;
  if (!$('power').dataset.sure) {
    $('power').textContent = on ? 'Matiin' : 'Nyalain';
    $('power').classList.toggle('solid', !on);
  }
  const gen = $('gen'), saved = D.settings.instruction || '';
  if (gen.dataset.saved === undefined || gen.value === gen.dataset.saved) gen.value = saved;
  gen.dataset.saved = saved;
  $('genSave').hidden = gen.value === saved;
  const listing = /^https?:\/\//.test(u.listing) ? h('a', { href: u.listing, target: '_blank', rel: 'noopener' }, new URL(u.listing).hostname) : null;
  $('unit').replaceChildren(...pairs([['Nama', u.name], ['Lokasi', u.where], ['Harga', u.price], ['Nomor admin', u.bot]].filter(x => x[1])),
    ...(listing ? [h('dt', null, 'Iklan'), h('dd', null, listing)] : []));
  $('log').replaceChildren(...(D.trail.length ? D.trail.map(t => {
    const l = D.leads.find(x => x.jid === t.jid);
    return h('li', null, h('time', null, when(t.ts)), h('p', null, l ? h('a', { href: '#lead=' + encodeURIComponent(l.jid) }, nameOf(l)) : null, l ? ', ' : null, did(t)));
  }) : [h('li.none', null, 'Belum ada aktivitas.')]));
}
$('power').addEventListener('click', e => {
  const on = D.settings.bot_on, job = async () => { await api('/api/leads/settings', { bot_on: !on }); await load(); };
  if (on) sure(e.currentTarget, 'Yakin matiin?', job); else busy(e.currentTarget, job);
});
$('gen').addEventListener('input', () => { $('genSave').hidden = $('gen').value === $('gen').dataset.saved; });
$('genForm').addEventListener('submit', e => {
  e.preventDefault();
  busy($('genSave'), async () => {
    $('gen').value = $('gen').value.trim();
    await api('/api/leads/settings', { instruction: $('gen').value });
    $('gen').dataset.saved = $('gen').value;
    toast('Tersimpan, dibaca admin mulai pesan berikutnya');
    await load();
  });
});

// --- start and keep up to date ---------------------------------------------------------------------------
function lost() { $('offline').hidden = false; }
/** Ask for a few bytes every 4 seconds and load everything only when something changed. */
async function poll() {
  if (document.hidden) return;
  if (!D || !$('offline').hidden || (await api('/api/leads/rev')).rev !== D.rev) await load();
}
addEventListener('hashchange', route);
phone.addEventListener('change', route);
route();
load().catch(lost);
setInterval(() => poll().catch(lost), 4000);
document.addEventListener('visibilitychange', () => { if (!document.hidden) poll().catch(lost); });
