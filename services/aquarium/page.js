import {river, place, SIDE} from './field.js'
import {Planet, anatomy, controls, ball, gear} from './planet.js'
import {Fate, FATES, LOUD, tales as told} from './fate.js'
const $ = s => document.querySelector(s), el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids.filter(k => k != null && k !== false && k !== 0)); return e }
const TZ = {}, n = x => Math.round(x).toLocaleString('ru'), pct = x => x < .01 ? 'меньше 1 %' : Math.round(x * 100) + ' %'
const when = t => new Date(t * 1000).toLocaleString('ru', {...TZ, day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'}).replace(',', '')
const plural = (k, one, few, many) => { const a = k % 10, b = k % 100; return n(k) + ' ' + (a === 1 && b !== 11 ? one : a > 1 && a < 5 && (b < 12 || b > 14) ? few : many) }
const cmds = k => plural(k, 'команда', 'команды', 'команд'), any = a => a[Math.random() * a.length | 0]
const ROLE = {free: 'копирует себя сам', parasite: 'паразит, живёт чужим кодом', thief: 'заставляет чужих копировать себя', social: 'живёт общиной', hunter: 'хищник, ест соседей'}
const DIGITS = '0123456789abcdefghijklmnopqrstuv'
const OPS = ['метка 0', 'метка 1', 'сделать число C нечётным или чётным', 'удвоить C', 'обнулить C', 'пропустить следующую, если C не ноль', 'посчитать длину: C = A − B', 'отступить назад: A = A − C', 'A на шаг вперёд', 'B на шаг вперёд', 'C меньше на один', 'C больше на один',
  'запомнить A', 'запомнить B', 'запомнить C', 'запомнить D', 'вспомнить A', 'вспомнить B', 'вспомнить C', 'вспомнить D', 'прыгнуть к метке', 'прыгнуть к метке назад', 'вызвать кусок кода по метке', 'вернуться из вызова',
  'D = C', 'B = A', 'скопировать одну команду потомку', 'найти метку рядом', 'найти метку позади', 'найти метку впереди', 'занять место под потомка', 'отпустить потомка жить']
const kind = c => c === 26 ? 'copy' : c > 29 ? 'born' : ''
const clanName = id => head?.mine.find(m => m.id === id)?.name
const latin = s => el('span', {className: 'sp' + (s.role === 'parasite' ? ' pest' : s.mine ? ' mine' : ''), textContent: s.ru})

// Для замеров скорости: ?zoom=0.9 ставит камеру и выключает кино, ?face=512 берёт текстуры поменьше.
const ask0 = new URLSearchParams(location.search)
let head, list = [], byUid = new Map(), species = new Map(), chosen = null, aim = null, fast = false, past = {points: [], book: {}, log: []}, hover = () => null, tab = null, P = null, face = null
try { P = new Planet($('#planet'), {onframe: beat, face: +ask0.get('face') || 1024}) }
catch { $('#hint').textContent = 'Браузер не умеет WebGL 2, планету не нарисовать. Список и летопись работают.' }
if (P && ask0.has('zoom')) { P.zoom = P.zoomTo = +ask0.get('zoom') }
const portrait = el('canvas', {id: 'portrait'}); portrait.setAttribute('aria-hidden', 'true')
const pose = (box, sp) => { if (!P) return; if (portrait.parentNode !== box) box.append(portrait); face ||= new Planet(portrait, {portrait: true}); face.sit(sp) }

// ---------- подсказка внизу ----------
let hintUntil = 0
function hint(parts, sec = 8) { const h = $('#hint'); if (!parts) { h.style.opacity = 0; hintUntil = 0; return } h.replaceChildren(...[parts].flat()); h.style.opacity = 1; hintUntil = performance.now() + sec * 1000 }

// ---------- данные ----------
let asking = null
const pull = () => asking ||= ask().finally(() => { asking = null })
async function frame() { if (!document.hidden) await pull(); setTimeout(frame, 1000) }
async function ask() {
  try {
    const r = await fetch('/api/frame' + (fast ? '?fast' : '')); if (!r.ok) throw Error(r.status)
    const buf = await r.arrayBuffer(), v = new DataView(buf), len = v.getUint32(0, true), before = species, first = !head
    head = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, len)))
    const slots = new Map(head.species.map(s => [s.slot, s])); list = []
    for (let o = 4 + len; o < buf.byteLength; o += 24) list.push({uid: v.getUint32(o, true), start: v.getInt32(o + 4, true), size: v.getUint16(o + 8, true), sp: slots.get(v.getUint16(o + 10, true)), host: v.getUint16(o + 12, true), dsize: v.getUint16(o + 14, true), dstart: v.getInt32(o + 16, true), gear: v.getUint32(o + 20, true)})
    byUid = new Map(list.map(c => [c.uid, c])); species = new Map(head.species.map(s => [s.id, s]))
    const w = head.world
    if (P) {
      P.sync(list.concat(list.filter(c => c.dsize).map(c => ({uid: c.uid + ':' + c.dstart, of: c.uid, start: c.dstart, size: c.dsize, sp: c.sp, gear: c.gear, bud: true}))))
      P.attach(list.filter(c => c.host && c.sp.role === 'parasite').map(c => [c.uid, list[c.host - 1].uid]))
      P.winter = w.winter; P.lagoon = w.lagoon; P.drought(w.dry_left ? {x: w.dry_x, y: w.dry_y, r: w.dry_r} : null)
    }
    if (lost) { lost = false; hint(null) }
    if (first) hint(null); else news(before)
    fate.see(head)
    const last = head.log.at(-1); show(); if (head.last !== past.last || last && last.t + last.kind !== past.tail) await history(); if (first) away()
  } catch (e) { if (e instanceof TypeError || +e.message) { lost = true; hint('Нет связи с homebox, пробую снова.', 1e6) } else { console.error(e) } }
}
let lost = false

// ---------- кино: камера сама летает к событиям ----------
let cinema = false, nextShot = 0, lastKind = '', starring = 0, touched = performance.now(), found = [], tales = []
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
function news(before) {
  for (const s of head.species) if (!before.has(s.id) && s.role !== 'parasite') found.push({id: s.id, t: performance.now()})
  found = found.filter(f => performance.now() - f.t < 60000).slice(-60)
}
const members = id => list.filter(c => c.sp.id === id && c.size)
const SHOTS = {
  hero() { const g = head.game; return g && !g.over && byUid.has(g.hero) && {uid: g.hero, zoom: .84, sec: 40, text: [`${g.name}, глава рода`]} },
  eon() { const e = head.fate.eon; return e && {dir: P.front, zoom: 0, sec: 16, text: [FATES[e[0]][0] + (e[3] > 4 ? `. Погибло ${e[3]} % жизни` : '')]} },
  mind() { const m = head.fate.mind, c = m && any(list.filter(c => c.sp.mine === m[0])); return c && {uid: c.uid, zoom: .74, sec: 24, text: [`Разумный род ${m[1]}, живых ${n(list.filter(c => c.sp.mine === m[0]).length)}`]} },
  alien() { const c = any(list.filter(c => c.sp.alien)); return c && {uid: c.uid, zoom: .86, sec: 20, text: ['Пришельцы ', el('span', {className: 'sp mine', textContent: clanName(c.sp.mine) || c.sp.ru})]} },
  monster() { const e = past.log.filter(e => e.kind === 'monster' && species.has(e.id)).at(-1), c = e && any(members(e.id)); return c && {uid: c.uid, zoom: .92, sec: 20, text: ['Монстр ', latin(c.sp), `: ${looks(c.sp)}`]} },
  beast() { const b = head.fate.beast; return b && byUid.has(b[0]) && {uid: b[0], zoom: .48, sec: 30, text: ['Чудовище на охоте']} },
  pest() { const c = any(list.filter(c => c.host && c.sp.role === 'parasite')); return c && {uid: c.uid, zoom: .88, text: ['Паразит ', latin(c.sp), ' читает чужой код']} },
  fresh() { const f = found.filter(f => species.has(f.id)).map(f => species.get(f.id)).sort((a, b) => b.alive - a.alive)[0], c = f && any(members(f.id)); if (!c) return; found = found.filter(x => x.id !== f.id); return {uid: c.uid, zoom: .93, text: [latin(f), ', новый вид']} },
  king() { const s = any([...head.species].sort((a, b) => b.alive - a.alive).slice(0, 5)), c = s && any(members(s.id)); return c && {uid: c.uid, zoom: .9, text: [latin(s), `, живых ${n(s.alive)}`]} },
  planet() { const c = any(list); return c && {dir: ball(...middle(c)), zoom: 0, text: [plural(head.world.alive, 'живая программа', 'живые программы', 'живых программ')]} },
  tale() { const e = tales.pop(); return e && {dir: null, zoom: 0, text: TALE[e.kind](e)} }}
const middle = c => { const p = place[c.start + (c.size >> 1)]; return [p % SIDE, p / SIDE | 0] }
function shoot() {
  const wide = ['planet', 'tale', 'eon'].includes(lastKind)
  const order = !wide ? ['tale', 'eon', 'planet'] : head.fate.beast && starring++ % 2 ? ['beast'] : [['monster', 'mind', 'alien', 'pest', 'fresh'].sort(() => Math.random() - .5), 'hero', 'fresh', 'king'].flat()   // вся планета, потом глава рода или кто-то ещё, и снова вся
  for (const k of order) {
    if (k === lastKind) continue
    const s = SHOTS[k](); if (!s) continue
    lastKind = k; nextShot = performance.now() + (s.sec || 14) * 1000; P.drift = true
    if (s.uid) P.chase(s.uid, s.zoom, 5); else P.fly(s.dir || P.front, s.zoom, 5)
    return hint(s.text, 9)
  }
}
function film(on) { cinema = on && !!P; $('#cinema').setAttribute('aria-pressed', cinema); if (P) P.drift = cinema; if (cinema) { nextShot = 0; watch(null) } else if (performance.now() < hintUntil && !aim) hint(null) }
function touch() { touched = performance.now(); if (cinema) film(false); if (P) P.drift = false }
for (const e of ['pointerdown', 'keydown', 'wheel']) addEventListener(e, () => { touched = performance.now() }, {passive: true})

// ---------- слежка за одной программой ----------
let hero = null, trace = [], played = 0, kids = 0
async function watch(uid) {
  hero = uid; trace = []; if (P) { P.step = -1; if (!uid) P.follow = null }
  if (!uid) return
  const c = byUid.get(uid); P?.chase(uid, Math.max(.88, P.zoom)); kids = 0
  await openCard(c?.sp.id, uid)
}
async function peek() {
  const me = hero
  if (me && !document.hidden) {
    const r = await fetch('/api/creature/' + me).catch(() => null)
    if (hero === me && r?.status === 404) {
      const c = P?.dying.find(c => c.uid === me), child = c?.child && byUid.has(c.child) ? c.child : null
      const next = child ?? list.find(x => x.sp.id === chosen)?.uid
      hint([child ? 'Погибла. Дальше её потомок' : next ? 'Погибла. Дальше её родня' : 'Погибла последней в своём виде'], 6)
      if (next) { await watch(next) } else { hero = null; if (P) P.follow = null; $('#doing') && ($('#doing').textContent = 'Программа погибла.') }
    } else if (hero === me && r?.ok) {
      const d = await r.json(); trace.push(...d.trace); if (trace.length > 900) trace = trace.slice(-400)
      const life = $('#life'); if (life) life.textContent = `Возраст ${plural(d.age, 'ход', 'хода', 'ходов')}, потомков ${n(d.births)}.` + (d.dsize ? ` Строит следующего: ${Math.min(d.wrote, d.dsize)} из ${n(d.dsize)}.` : '')
    }
  }
  setTimeout(peek, 700)
}
function beat() {                                                     // каждый кадр: проигрываем исполненные команды
  const t = performance.now()
  if (hintUntil && t > hintUntil) hint(null)
  if (cinema && head && t > nextShot && !document.hidden) shoot()
  if (!cinema && !reduced && !ask0.has('zoom') && !tab && $('#fates').hidden && !hero && !aim && head && t - touched > (P.greeted ? 90000 : 7000)) { P.greeted = true; lastKind = 'planet'; film(true) }
  if (!hero || !trace.length) return
  const go = Math.max(1, trace.length / 55 | 0); if (go === 1 && t - played < 45) return
  played = t; let s; for (let i = 0; i < go && trace.length; i++) s = trace.shift()
  const [owner, off] = s, mine = owner === hero, own = byUid.get(owner), c = byUid.get(hero), box = $('#live'); if (!box || !c) return
  P.step = mine ? off : -1; box.querySelector('.on')?.classList.remove('on'); if (mine) box.children[off]?.classList.add('on')
  const op = mine ? DIGITS.indexOf(c.sp.code[off]) : own ? DIGITS.indexOf(own.sp.code[off]) : off, name = OPS[op] || ''
  $('#doing').replaceChildren(...(mine ? [`Команда ${off + 1}: ${name}.`] : own ? [el('b', {className: own.sp.id === c.sp.id ? '' : 'pest', textContent: own.sp.id === c.sp.id ? 'Читает код родни' : 'Читает чужой код'}), ' у ', latin(own.sp), `: ${name}.`] : [`Исполняет код, оставшийся от погибших: ${name}.`]))
}

// ---------- указатель ----------
const tip = $('#tip')
function float(ev, text) { tip.hidden = !text; if (!text) return; tip.replaceChildren(...text); tip.style.left = Math.min(ev.clientX + 16, innerWidth - tip.offsetWidth - 4) + 'px'; tip.style.top = Math.max(4, ev.clientY - 44) + 'px' }
if (P) controls(P, {touch, hover: (c, ev) => float(ev, c && (c.uid === P.beast ? ['Чудовище'] : [latin(c.sp), c.sp.mine ? `, род ${clanName(c.sp.mine)}` : ''])),
  click: (c, at) => { if (aim) { if (HAND.has(aim)) fate.hit(aim, c, at); else if (at) strike(at); else hint('Попади по планете.', 4); return } touch(); if (c) watch(c.bud ? c.of : c.uid); else { hero = null; P.follow = null; P.step = -1; if (tab === 'card') turnTab(null) } }})

// ---------- бедствия и выпуск ----------
const AIM = {meteor: 'Нажми, куда упадёт метеорит', drought: 'Нажми, где пересохнет вода', release: 'Нажми, где их выпустить'}, HAND = new Set(['gift', 'cross', 'mind'])
function take(kind) {
  aim = aim === kind ? null : kind; document.body.classList.toggle('aim', !!aim); touch()
  if (aim) { turnTab(null); if (P && P.zoom > .75 && !HAND.has(aim)) { hero = null; P.follow = null; P.zoomTo = .5 } hint(AIM[aim] || fate.text(aim), 1e6) } else hint(null)
}
async function strike([x, y]) {
  const kind = aim, body = {x, y}; if (kind === 'release') Object.assign(body, {code: draft.map(c => DIGITS[c]).join(''), name: $('#name').value.trim()})
  take(kind)
  const r = await fetch('/api/' + kind, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}).catch(() => null), d = r ? await r.json().catch(() => ({})) : {}
  if (!r || !r.ok) return hint('Не вышло: ' + (d.error || 'нет связи с homebox') + '.', 7)
  if (kind === 'meteor') { P.meteor(x, y); P.fly(ball(x, y), Math.min(P.zoom, .3), 1.1); setTimeout(() => hint(`Погибло ${plural(d.dead, 'программа', 'программы', 'программ')}`), 1500) }
  else if (kind === 'drought') hint('Засуха началась')
  else { await pull(); await pull(); fate.show(); hint(`Теперь история о роде ${body.name}`, 9) }
}
$('#drought').onclick = () => take('drought'); $('#meteor').onclick = () => take('meteor')
$('#fast').onclick = () => { fast = !fast; $('#fast').setAttribute('aria-pressed', fast) }
$('#cinema').onclick = () => { const on = !cinema; if (on && tab) turnTab(null); film(on) }
$('#whole').onclick = () => { touch(); hero = null; chosen = null; P?.choose(null); turnTab(null); P?.fly(P.front, 0, 1.6) }
addEventListener('keydown', e => { if (e.key === 'Escape') aim ? take(aim) : turnTab(null) })

// ---------- как оно выглядит, словами ----------
const NUM = [, 'одна', 'две', 'три', 'четыре']
function looks(sp) {
  const a = anatomy(sp), d = a.data, [heads, eyes, horn, pairs] = [d[59], d[60], d[62], d[64]], out = []
  if (a.beast) { if (heads > 1) out.push(plural(heads, 'голова', 'головы', 'голов').replace(/^\d+/, NUM[heads])); out.push(pairs ? plural(pairs * 2, 'нога', 'ноги', 'ног') : 'без ног') }
  if (eyes > 2) out.push(plural(eyes, 'глаз', 'глаза', 'глаз')); if (a.beast && horn) out.push('рога')
  const g = sp.gear ?? gear(sp.code || ''); ['пасть', 'панцирь', 'шипы', , , 'парус', , 'светящееся сердце'].forEach((w, k) => { if (w && g >> 2 * k & 3) out.push(w) })
  return out.slice(0, 5).join(', ')
}

// ---------- панель ----------
function shift() { if (P) P.shiftTo = !tab ? [0, 0] : innerWidth <= 760 ? [0, .5] : [-$('#panel').offsetWidth / innerWidth, 0] }
function turnTab(t) {
  if (!$('#fates').hidden) fate.close()
  tab = t; $('#panel').hidden = !t
  for (const s of document.querySelectorAll('#panel > section')) s.hidden = s.id !== t
  $('#menu').textContent = !t ? 'Меню' : t === 'home' || t === 'away' ? 'Закрыть' : 'Назад'; $('#menu').setAttribute('aria-expanded', !!t); document.body.classList.toggle('open', !!t)
  if (t !== 'card') { chosen = null; hero = null; P?.choose(null); if (P && !cinema) { P.follow = null; P.step = -1 } }
  shift()
  $('#panel').scrollTop = 0
  if (t === 'home') { const g = head?.game, c = g && byUid.get(g.hero) || any(list); if (c) pose($('#star'), c.sp) }
  if (t === 'people' && head) show(); if (t === 'past') draw(); if (t === 'lab') bench(); if (t && cinema) film(false)
}
for (const b of document.querySelectorAll('[data-tab]')) b.onclick = () => turnTab(b.dataset.tab)
$('#menu').onclick = () => { if (!$('#fates').hidden) return turnTab(null); turnTab(!tab ? 'home' : tab === 'home' || tab === 'away' ? null : tab === 'card' ? 'people' : tab === 'lab' ? 'small' : 'home') }

const row = (s, note) => { const b = el('button', {className: 'row', onclick: () => openCard(s.id)}, latin(s), el('span', {className: 'dim', textContent: n(s.alive)}), el('small', {textContent: note || ROLE[s.role]})); b.dataset.id = s.id; return b }
function show() {
  const w = head.world, sp = [...head.species].sort((a, b) => b.alive - a.alive)
  if (tab === 'people') {
    const box = $('#list'), focus = document.activeElement?.dataset?.id; box.replaceChildren(...sp.slice(0, 6).map(s => row(s))); if (focus) box.querySelector(`[data-id="${focus}"]`)?.focus({preventScroll: true})
    $('#sum').textContent = `И ещё ${plural(Math.max(0, sp.length - 6), 'вид', 'вида', 'видов')}. Всего ${plural(w.alive, 'программа', 'программы', 'программ')}.`
  }
  if (tab === 'lab') clans()
}

// ---------- карточка вида ----------
async function openCard(id, uid = null) {
  if (!id) return
  if (tab !== 'card') turnTab('card')
  if (cinema) film(false)
  chosen = id; hero = uid; P?.choose(uid ? null : id)
  if (!uid && P) { P.follow = null; P.step = -1; const m = any(members(id)); if (m) P.fly(ball(...middle(m)), Math.min(P.zoom, .3), 2) }
  const r = await fetch('/api/species/' + id).catch(() => null), s = r?.ok ? await r.json() : null; if (s) s.code2 = [...s.code].map(c => DIGITS.indexOf(c))
  if (chosen !== id || tab !== 'card') return
  const box = $('#card')
  if (!s) return box.replaceChildren(el('p', {textContent: 'Этот вид был редким и давно вымер, записей о нём не осталось.'}))
  const code = el('div', {className: 'code', id: 'live', role: 'img', ariaLabel: 'Программа вида, ' + cmds(s.len)}, ...s.code2.map(c => el('span', {className: kind(c), title: OPS[c]})))
  const item = k => el('li', {}, el('button', {onclick: () => openCard(k.id)}, latin(k), el('span', {className: 'dim', textContent: ', ' + cmds(k.len)})))
  const has = s.code2.includes(26), first = s.line[s.line.length - 1], stand = el('div')
  const acts = el('div', {className: 'acts'},
    !uid && s.alive && P && el('button', {className: 'link', textContent: 'Следить за одной', onclick: () => { const m = any(members(s.id)); if (m) watch(m.uid) }}),
    P && el('button', {className: 'link', textContent: s.alive ? 'Изменить и выпустить' : 'Оживить', onclick: () => { draft = [...s.code2]; at = null; $('#name').value ||= s.ru.split(' ')[0]; turnTab('lab') }}))
  box.replaceChildren(stand, el('h2', {textContent: s.ru}),
    el('p', {}, el('span', {className: s.role === 'parasite' ? 'pest' : '', textContent: ROLE[s.role][0].toUpperCase() + ROLE[s.role].slice(1)}), s.alive ? `. Живых ${n(s.alive)}.` : '. Вымер.'),
    el('p', {className: 'dim', textContent: (t => t && t[0].toUpperCase() + t.slice(1) + '.')(looks(s))}),
    ...(uid ? [code, el('p', {id: 'doing', textContent: 'Жду её ход.'})] : []), acts,
    el('details', {}, el('summary', {textContent: 'Подробнее'}),
      uid && el('p', {id: 'life', className: 'dim'}),
      el('p', {textContent: `${cmds(s.len)}` + (first && first.len !== s.len ? `, у первого предка было ${n(first.len)}. ` : '. ') + `Больше всего было ${n(s.peak)}, всего родилось ${n(s.births)}. ` + (has ? '' : 'Своей команды копирования нет. ') + (s.stolen > .02 ? `Заставил чужих сделать ${pct(Math.min(1, s.stolen))} своих копий. ` : '')}),
      !uid && code, el('p', {className: 'dim', textContent: 'Тёмный квадрат копирует, серый занимает место и рождает.'}),
      s.line.length && el('h2', {textContent: 'Предки'}), s.line.length && el('ul', {className: 'line'}, ...s.line.map(item)),
      s.kids.length && el('h2', {textContent: 'Потомки'}), s.kids.length && el('ul', {className: 'line'}, ...s.kids.map(item))))
  pose(stand, s); $('#panel').scrollTop = 0
}

// ---------- мастерская ----------
const BASES = {'Первый предок': [1, 1, 1, 1, 4, 2, 3, 3, 24, 28, 0, 0, 0, 0, 7, 25, 29, 0, 0, 0, 1, 8, 6, 1, 1, 0, 1, 30, 22, 0, 0, 1, 1, 31, 20, 0, 0, 1, 0, 5, 1, 1, 0, 0, 12, 13, 14, 1, 0, 1, 0, 26, 10, 5, 20, 0, 1, 0, 0, 8, 9, 20, 0, 1, 0, 1, 5, 1, 0, 1, 1, 18, 17, 16, 23, 1, 1, 1, 0, 5],
  'Паразит': [1, 1, 1, 1, 4, 2, 3, 3, 24, 28, 0, 0, 0, 0, 7, 25, 29, 0, 0, 0, 1, 8, 6, 1, 1, 0, 1, 30, 22, 0, 0, 1, 1, 31, 20, 0, 0, 1, 0, 5, 1, 1, 1, 0, 5]}
// Последняя команда у предка ничего не решает, меняем её: так твой род не спутать с дикой роднёй.
const fresh = code => [...code.slice(0, -1), 6 + (Math.random() * 14 | 0)]
let draft = null, at = null
const strong = () => { const s = head?.species.filter(s => s.role === 'free').sort((a, b) => b.alive - a.alive).slice(0, 12); return s?.length ? [...any(s).code].map(c => DIGITS.indexOf(c)) : fresh(BASES['Первый предок']) }
function bench() {
  draft ||= strong()
  $('#bases').replaceChildren(...Object.entries(BASES).map(([k, v]) => el('button', {className: 'link', textContent: k, onclick: () => { draft = fresh(v); at = null; bench() }})), el('button', {className: 'link', textContent: 'Сильный житель', onclick: () => { draft = strong(); at = null; bench() }}))
  const sp = {id: 'draft', genus: 7, ru: '', hue: draft.reduce((a, c, i) => a + c * (i % 7 + 1), 0) / 997 % 1, role: draft.includes(26) ? 'free' : 'parasite', len: draft.length, code: draft.map(c => DIGITS[c]).join('')}
  if (face) face.rows.delete('draft'); pose($('#stand'), sp)
  $('#code').replaceChildren(...draft.map((c, i) => el('button', {className: `cell ${kind(c)}${i === at ? ' on' : ''}`, title: `${i + 1}: ${OPS[c]}`, ariaLabel: `Команда ${i + 1}: ${OPS[c]}`, onclick: () => { at = i; bench(); $('#code').children[i].focus() }})))
  $('#edit').replaceChildren(at == null ? el('p', {className: 'dim', textContent: `${cmds(draft.length)}. Нажми на квадрат, чтобы заменить команду.` + (draft.includes(26) ? '' : ' Команды копирования нет: выживет, только если рядом есть чей код использовать.')})
    : el('label', {}, `Команда ${at + 1}`, el('select', {onchange: e => { draft[at] = +e.target.value; bench() }}, ...OPS.map((o, i) => el('option', {value: i, textContent: o, selected: draft[at] === i})))))
  $('#less').disabled = draft.length <= 12; $('#more').disabled = draft.length >= 240; if (head) clans()
}
$('#luck').onclick = () => { at = Math.random() * draft.length | 0; draft[at] = Math.random() * 32 | 0; bench() }
$('#more').onclick = () => { const i = at == null ? draft.length : at + 1; draft.splice(i, 0, 0); at = i; bench() }
$('#less').onclick = () => { draft.splice(at ?? draft.length - 1, 1); at = null; bench() }
$('#release').onclick = () => { if (!P) return; if (!$('#name').value.trim()) { $('#name').focus(); return hint('Дай роду имя, чтобы потом его найти.', 5) } take('release') }
const lived = s => s < 5400 ? plural(Math.max(1, Math.round(s / 60)), 'минуту', 'минуты', 'минут') : s < 172800 ? plural(Math.round(s / 3600), 'час', 'часа', 'часов') : plural(Math.round(s / 86400), 'день', 'дня', 'дней')
function clans() {
  const box = $('#mine'); if (!head.mine.length) return box.replaceChildren()
  const gone = m => m.end ? `прожил ${lived(m.end - m.t)}` : plural(m.kinds, 'вид', 'вида', 'видов')
  box.replaceChildren(el('h2', {textContent: 'Твои роды'}), ...head.mine.map(m => { const s = head.species.filter(s => s.mine === m.id).sort((a, b) => b.alive - a.alive)[0], b = el('button', {className: 'row', disabled: !s, onclick: () => { const c = any(members(s.id)); if (c) watch(c.uid) }}, el('span', {className: 'sp mine', textContent: m.name}), el('span', {className: 'dim', textContent: m.end ? '' : n(m.alive)}), el('small', {textContent: gone(m)})); return b }))
}

// ---------- прошлое ----------
const link = e => el('button', {className: 'sp', textContent: e.ru, onclick: () => openCard(e.id)})
const TALE = {
  start: () => ['Мир создан: случайный шум и девять копий одного предка из 80 команд.'], king: e => [link(e), ` захватил ${pct(e.share)} планеты.`],
  plague: e => ['Эпидемия паразитов, их ', pct(e.share), ' населения. Больше всех ', link(e), `, ${cmds(e.len)}.`], cured: () => ['Эпидемия прошла: паразитов почти не осталось.'],
  longest: e => ['Самая длинная программа за всё время: ', link(e), `, ${cmds(e.len)}.`], shortest: e => ['Самая короткая программа за всё время: ', link(e), `, ${cmds(e.len)}.`],
  meteor: e => [`Упал метеорит, погибло ${plural(e.dead, 'программа', 'программы', 'программ')}.`], drought: e => [e.real ? 'Homebox нагрелся, на части планеты засуха.' : 'Наслана засуха.'],
  lagoon: () => ['Одна долька планеты пересохла и стала лагуной: там жизнь начинается заново с первого предка.'],
  ...told(link, n), release: e => ['Ты выпустил род ', link(e), `, ${cmds(e.len)}.`], lost: e => ['Род ', link(e), ` вымер. Больше всего его было ${n(e.peak)}.`],
  winter: () => ['Пропал интернет, наступила зима.'], spring: () => ['Интернет вернулся, зима кончилась.'], reseed: () => ['Жизнь погибла полностью. Homebox подселил предка заново.']}
const MARK = {meteor: '#ffffff', drought: '#b98a3a', release: '#b98a3a'}
async function history() {
  const old = past.log.length ? past.log[past.log.length - 1].t : Infinity
  past = await (await fetch('/api/history')).json(); past.last = head.last; const z = past.log.at(-1); past.tail = z && z.t + z.kind; draw()
  tales.push(...past.log.filter(e => e.t > old && ['cured', 'lagoon', 'lawend', ...LOUD].includes(e.kind)).slice(-2))
  $('#log').replaceChildren(...[...past.log].reverse().slice(0, 12).map(e => el('li', {}, el('time', {textContent: when(e.t)}), el('span', {}, ...(TALE[e.kind]?.(e) || [e.kind])))))
}
// Пока тебя не было: четыре самых заметных события с прошлого захода.
const SEEN = 'aquarium-seen', store = {get: () => { try { return +localStorage.getItem(SEEN) || 0 } catch { return 0 } }, set: () => { try { localStorage.setItem(SEEN, Date.now() / 1000 | 0) } catch { } }}
function away() {
  const since = store.get(); store.set(); setInterval(() => { if (!document.hidden) store.set() }, 20000)
  if (!since || Date.now() / 1000 - since < 1800) return
  const news = past.log.filter(e => e.t > since && LOUD.includes(e.kind)), best = [...news].sort((a, b) => LOUD.indexOf(a.kind) - LOUD.indexOf(b.kind)).slice(0, 4).sort((a, b) => a.t - b.t); if (!best.length) return
  const freak = news.filter(e => e.kind === 'monster').at(-1)
  if (freak) fetch('/api/species/' + freak.id).then(r => r.ok ? r.json() : null).then(s => { if (s && tab === 'away') { pose($('#freak'), s); $('#freak').append(el('p', {className: 'dim'}, 'Монстр ', latin(s), `: ${looks(s)}.`)) } }).catch(() => {})
  $('#freak').replaceChildren(); $('#missed').replaceChildren(...best.map(e => el('li', {}, ...TALE[e.kind](e)))); turnTab('away')
}
function draw() {
  if (tab !== 'past') return
  const p = past.points; hover = river($('#river'), p, past.book, {marks: past.log.filter(e => MARK[e.kind]).map(e => ({t: e.t, color: MARK[e.kind]}))})
  $('#axis').replaceChildren(...(p.length < 2 ? [el('span', {textContent: 'История копится, загляни через пару минут.'})] : [el('span', {textContent: when(p[0][0])}), el('span', {textContent: 'сейчас'})]))
}
$('#river').onpointermove = ev => { const h = hover(ev); float(ev, h && (h.sp ? [latin(h.sp), `${h.sp.role === 'parasite' ? ', паразиты' : ''}, ${pct(h.share)}, ${when(h.t)}`] : [`Редкие роды, ${when(h.t)}`])) }
$('#river').onpointerleave = () => { tip.hidden = true }
$('#river').onclick = ev => { const h = hover(ev); if (h?.sp) openCard(h.sp.top) }
addEventListener('resize', () => { if ($('#fates').hidden) shift(); draw() })
$('#go').onclick = () => { turnTab(null); fate.show() }
const fate = new Fate({P, $, el, hint, pull, turnTab, n, film, take, latin, ball})
frame(); peek()
