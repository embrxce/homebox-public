// Вмешательства и перекрёстки мира. Всё считает homebox (fate.py, game.py), здесь экран: кто сейчас главный род, что можно сделать, что случилось, пока тебя не было.
const PARTS = [['Пасть', 'Есть соседей'], ['Панцирь', 'Труднее съесть'], ['Шипы', 'Ранят нападающего'], ['Замок', 'Паразит не прочтёт код'],
  ['Лист', 'Кормится светом'], ['Парус', 'Дети улетают дальше'], ['Стая', 'Родня рядом защищает'], ['Сердце', 'Долгая жизнь на глубине']]
const LAWS = {storm: ['Буря мутаций', 'Дети рождаются непохожими на родителей'], night: ['Вечная ночь', 'Листья больше не кормят'], small: ['Большим быть дорого', 'Выживает мелочь'], peace: ['Перемирие', 'Дикие хищники голодают']}
const GOAL = {eaten: k => `съесть ${k} соседей`, alive: k => `вырасти до ${k}`, terror: k => `убить ${k} грозных хищников`, share: k => `занять ${k} % планеты`}
const WITH = ['пасть', 'панцирь', 'шипы', 'замок', 'лист', 'парус', 'стаю', 'сердце']
// Большие события: имя, что будет, сколько длится, и как планета показывает это заранее, пока выбираешь.
export const FATES = {
  ice: ['Ледниковый период', 'Лёд ползёт от полюсов к экватору. Выживут те, кто успеет отрастить панцирь или сбиться в стаю.', 'Два часа', {ice: .7}],
  split: ['Раскол планеты', 'Планета лопнет на четыре куска. На каждом жизнь пойдёт своим путём, потом они встретятся снова.', 'Три часа', {split: 1}],
  flood: ['Великий потоп', 'Вода поднимется почти до вершин. Останутся те, кто живёт на горах, и те, у кого есть парус.', 'Полтора часа', {flood: 1}],
  burst: ['Гамма-вспышка', 'Рядом взорвалась звезда. Каждый четвёртый ребёнок родится мутантом.', 'Шесть минут, а потомки останутся', {gamma: 1}],
  alien: ['Пришельцы', 'Упадут три капсулы с чужой жизнью. Её код вывернут наизнанку, паразиты его не прочтут.', 'Пока их не съедят', {}],
  mind: ['Разум', 'Один род начнёт думать сообща: охотиться втроём, делиться едой и придумывать себе новые части тела.', 'Два часа', {night: 1}],
  past: ['Гости из прошлого', 'Пять вымерших видов вернутся разом туда, где их уже никто не помнит.', 'Приживутся или нет, видно через двадцать минут', {}],
  beast: ['Чудовище', 'Проснётся великан и пойдёт есть всех подряд. Остановят его только шипы.', 'Пока не наестся или не погибнет', {}]}
const DONE = {last: ['спас последних', 'дал вымереть последним'], comet: ['впустил комету с чужой жизнью', 'дал комете врезаться'], beast: ['разбудил чудовище', 'оставил чудовище спать'], rival: ['породнил соперников', 'раздал соперникам пасти'], sun: ['выбрал вечную ночь', 'выбрал бурю мутаций']}

// Летопись: строки для истории, кино и сводки. link делает имя вида ссылкой на его карточку.
export const tales = (link, n) => ({
  gift: e => ['Ты подарил ', WITH[e.part], ', от дара пошёл ', link(e), '.'], cross: e => [`Ты скрестил: ${e.a} и ${e.b}. Родился `, link(e), '.'],
  fruit: e => e.alive ? [link(e), {gift: ', твой дар', cross: ', твоё скрещивание', comet: ', гость с кометы', alien: ', пришельцы', past: ', гость из прошлого'}[e.what], `: потомков уже ${n(e.alive)}.`] : [{gift: 'Дар не прижился: ', cross: 'Скрещивание не удалось: ', comet: 'Гости с кометы не выжили: ', alien: 'Пришельцы не прижились: ', past: 'Гость из прошлого вымер снова: '}[e.what], link(e), '.'],
  law: e => [`Новый закон: ${LAWS[e.what][0].toLowerCase()}.`], lawend: () => ['Закон кончился, всё по-старому.'],
  beast: e => [e.by === 'world' ? 'Мир решил сам: проснулось чудовище.' : 'Проснулось чудовище.'], beastend: e => e.how === 'slain' ? ['Чудовище убито шипами. Последний удар нанёс ', link(e), `. Успело съесть ${n(e.ate)}.`] : [e.how === 'slept' ? `Чудовище съело ${n(e.ate)} и уснуло.` : `Чудовище погибло. Успело съесть ${n(e.ate)}.`],
  eon: e => [e.by === 'you' ? 'Ты выбрал: ' : 'Мир решил сам: ', FATES[e.what][0].toLowerCase(), ...(e.id ? [', ', link(e)] : []), '.'],
  eonend: e => [`${FATES[e.what][0]}: конец. `, e.what === 'burst' ? `Родилось мутантов: ${n(e.freaks)}, видов было ${n(e.before)}, стало ${n(e.after)}.` : `В худший час погибло ${e.low} % жизни, видов было ${n(e.before)}, стало ${n(e.after)}.`],
  mindend: e => [e.alive ? 'Разум угас у рода ' : 'Разумный род вымер: ', link(e), `. Съедено ${n(e.ate)}, было ${n(e.was)}, на вершине ${n(e.peak)}.`],
  monster: e => ['Родился монстр, какого ещё не было: ', link(e), '.'],
  chose: e => [e.by === 'you' ? `Ты ${DONE[e.what][e.pick]}.` : `Мир решил без тебя: ${DONE[e.what][e.pick]}.`],
  saga: e => ['Новый главный род: ', link(e), '.'], part: e => [`${e.ru}: отняли у добычи `, WITH[e.part], '.'],
  stage: e => [e.stage < 5 ? `${e.ru}: этап ${e.stage} из 5 пройден.` : `${e.ru}: победа, четверть планеты занята.`]})
export const LOUD = ['eonend', 'mindend', 'monster', 'beastend', 'eon', 'saga', 'stage', 'lost', 'fruit', 'plague', 'king']

export class Fate {
  constructor(ui) {
    Object.assign(this, ui); this.g = this.f = null; this.part = null; this.first = null; this.sent = 0
    const {$, el} = this
    $('#do').onclick = $('#big').onclick = () => this.open(); $('#goal').onclick = () => this.show()
    $('#gifts').replaceChildren(...PARTS.map(([name, about], k) => el('button', {className: 'gift', onclick: () => { this.part = k; this.take('gift') }}, el('b', {textContent: name}), el('small', {textContent: about}))))
    $('#laws').replaceChildren(...Object.entries(LAWS).map(([k, [name, about]]) => el('button', {className: 'gift', onclick: () => this.law(k)}, el('b', {textContent: name}), el('small', {textContent: about}))))
    $('#pair').onclick = () => { this.first = null; this.take('cross') }; $('#cross').onclick = () => this.open(this.f?.fork)
    $('#later').onclick = () => { this.later = this.f?.fork?.n; $('#fork').hidden = true; document.body.classList.remove('asking') }
  }
  async send(what, body) {
    if (this.busy) return {error: 'ещё делаю прошлое'}
    this.busy = true
    try { const r = await fetch('/api/' + what, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)}); return await r.json() } catch { return {error: 'нет связи с homebox'} } finally { this.busy = false }
  }
  fail(e) { this.hint('Не вышло: ' + e + '.', 6) }

  // --- каждый кадр с homebox ---
  see(head) {
    const {$, P} = this, g = this.g = head.game, f = this.f = head.fate, old = this.last || 0
    if (P) { P.me = g && !g.over ? g.hero : null; P.clan = g ? g.root : null; for (const [k, a, b] of head.bites) if (k > old && old) P.bite(a, b) }
    this.last = head.bites.at(-1)?.[0] || old
    const beast = f.beast?.[0] || null, eon = f.eon
    if (P) { P.beast = beast; P.event = eon ? {ice: {ice: eon[1]}, split: {split: eon[1]}, flood: {flood: eon[1]}, burst: {gamma: eon[1]}}[eon[0]] : {}; if (f.mind) P.clan = f.mind[0] }
    const now = [eon?.[0], f.mind && 'mind', beast && 'beast'].filter(Boolean), came = this.now && now.find(k => !this.now.includes(k)); this.now = now; if (came) this.herald(came)
    $('#goal').hidden = !g; if (g) {
      const [what, have, need] = g.goal || []
      $('#who').textContent = g.name; $('#score').textContent = g.over ? 'Вымер, скоро новый род' : what ? `Живых ${this.n(g.alive)}. Надо ${GOAL[what](need)}` + (what === 'alive' ? '' : `, сейчас ${have}`) : `Живых ${this.n(g.alive)}, победа`
    }
    const left = sec => sec > 5400 ? `ещё ${(sec / 3600).toFixed(1).replace('.', ',')} ч` : `ещё ${Math.max(1, Math.round(sec / 60))} мин`
    const line = eon ? `${FATES[eon[0]][0]}, ${left(eon[2])}` + (eon[3] > 4 ? `. Погибло ${eon[3]} %` : '') : beast ? `Чудовище съело ${this.n(f.beast[1])}, ран до гибели ${f.beast[2]}` : f.mind ? `Разум у рода ${f.mind[1]}, ${left(f.mind[2])}` : f.law ? `${LAWS[f.law[0]][0]}, ${left(f.law[1])}` : ''
    $('#rule').hidden = !line; $('#rule').textContent = line
    const q = f.fork?.n === this.later ? null : f.fork; $('#fork').hidden = !q; document.body.classList.toggle('asking', !!q)
    if (!$('#fates').hidden && this.n0 && this.n0 !== f.fork?.n) this.close()
  }
  // Почему событие сейчас нельзя устроить.
  busyWith(kind) { const f = this.f; return !f ? 'Нет связи' : FATES[kind][3].ice || FATES[kind][3].split || FATES[kind][3].flood || FATES[kind][3].gamma ? f.eon && `Сначала закончится другое: ${FATES[f.eon[0]][0].toLowerCase()}` : kind === 'mind' ? f.mind && `Разум уже есть у рода ${f.mind[1]}` : kind === 'beast' && f.beast ? 'Оно уже бродит' : '' }
  open(fork = null) {
    const {$, el, P} = this, kinds = fork?.pick || Object.keys(FATES); this.film(false); this.turnTab(null); this.n0 = fork?.n || 0
    $('#lead').textContent = fork ? 'Что будет с миром дальше?' : 'Что устроить планете?'; $('#deck').classList.toggle('three', !!fork)
    $('#deck').replaceChildren(...kinds.map((k, i) => {
      const [name, about, time] = FATES[k], no = this.busyWith(k), go = el('button', {className: 'main', disabled: !!no, textContent: fork ? 'Выбрать это' : k === 'mind' ? 'Выбрать, кому' : 'Начать', onclick: () => fork ? this.answer(i, k) : this.start(k)})
      const box = el('div', {className: 'fate'}, el('img', {src: `/art/${k}.jpg`, alt: ''}), el('button', {className: 'pick', ariaLabel: name, onclick: () => this.lean(k)}, el('span', {textContent: name})), el('div', {className: 'tell'}, el('b', {textContent: name}), el('p', {textContent: about}), el('p', {className: 'dim', textContent: no || time + '.'}), go))
      box.dataset.kind = k; box.onpointerenter = e => { if (e.pointerType === 'mouse') { clearTimeout(this.wait); this.wait = setTimeout(() => this.lean(k), 130) } }; return box
    }))
    $('#fates').hidden = false; document.body.classList.add('deck'); $('#menu').textContent = 'Закрыть'
    if (P) { P.follow = null; P.shiftTo = innerWidth <= 760 ? [0, .66] : [-$('#deck').offsetWidth / innerWidth, 0]; P.fly(P.front, 0, 1.6) }
    this.lean(kinds.find(k => !this.busyWith(k)) || kinds[0])
  }
  lean(kind) { for (const b of this.$('#deck').children) b.classList.toggle('on', b.dataset.kind === kind); if (this.P) this.P.preview = {...FATES[kind][3]} }
  close() { clearTimeout(this.wait); this.$('#fates').hidden = true; document.body.classList.remove('deck'); if (this.P) { this.P.preview = null; this.P.shiftTo = [0, 0] } }
  herald(kind) { const t = this.$('#title'); t.textContent = FATES[kind][0]; t.classList.remove('on'); void t.offsetWidth; t.classList.add('on') }
  async start(kind, body = {}) {
    if (kind === 'mind' && !body.uid) { this.turnTab(null); return this.take('mind') }
    const r = await this.send('eon', {kind, ...body}); if (r.error) return this.fail(r.error)
    await this.stage(kind, r)
  }
  // Что показать сразу после начала.
  async stage(kind, r) {
    const {P} = this; this.turnTab(null)
    if (kind === 'alien') { this.herald(kind); (r.at || []).forEach(([x, y], i) => setTimeout(() => P?.meteor(x, y), i * 700)); if (r.at) P?.fly(this.ball(...r.at[0]), .12, 1.4) }
    if (kind === 'past') this.herald(kind)
    await this.pull(); await this.pull()
    const say = {ice: 'Лёд пошёл от полюсов', split: 'Держись', flood: 'Вода поднимается', burst: 'Дети этих минут будут не похожи ни на кого'}[kind]; if (say) return this.hint(say, 9)
    if (kind === 'beast') { this.look(r.uid, .48); return this.hint('Боится только шипов', 8) }
    if (kind === 'mind' && r.kid) { this.look(r.kid, .8); return this.hint([this.latin(r), ' теперь думают сообща'], 9) }
    if (r.kid) setTimeout(() => { this.look(r.kid, .84); this.hint(kind === 'alien' ? [this.latin(r), ' осматриваются'] : `Вернулось видов: ${r.back}`, 9) }, kind === 'alien' ? 4200 : 2500)
  }
  show() { if (this.f?.beast) return this.look(this.f.beast[0], .48); if (this.g?.hero) this.look(this.g.hero, .86) }
  look(uid, zoom) { this.film(false); this.turnTab(null); this.P?.chase(uid, zoom, 2.4) }
  async answer(i, kind) {
    const q = this.f?.fork; if (!q) return this.close()
    const r = await this.send('fork', {n: q.n, pick: i}); if (r.error || r.missed) { this.turnTab(null); return this.fail(r.error || r.missed) }
    await this.stage(kind, r)
  }

  // --- что делает человек ---
  text(kind) { return {gift: `Нажми, кому подарить ${WITH[this.part]}`, cross: 'Нажми на первого', mind: 'Нажми на того, кто станет разумным'}[kind] }
  // true: действие закончено, прицел можно убрать
  async hit(kind, c, at) {
    if (!c) return this.hint('Нажми на само существо.', 4)
    const uid = c.bud ? c.of : c.uid, me = [uid, c.start]
    if (kind === 'mind') { this.take(kind); return this.start(kind, {uid, cell: c.start}) }
    if (kind === 'cross' && !this.first) { this.first = me; return this.hint('Теперь на второго, другого вида', 1e6) }
    this.take(kind); const r = kind === 'gift' ? await this.send('gift', {uid, part: this.part, cell: c.start}) : await this.send('cross', {a: this.first[0], b: uid, cell_a: this.first[1], cell_b: c.start}); this.first = null
    if (r.error) return this.fail(r.error)
    await this.pull(); await this.pull(); this.look(r.kid, .88); this.hint(kind === 'gift' ? 'Прижилось у детей. Что вышло, скажу через двадцать минут' : [this.latin(r), ', такого ещё не было'], 9)
  }
  async law(kind) {
    const r = await this.send('law', {kind}); if (r.error) return this.fail(r.error)
    this.turnTab(null); this.pull(); this.hint(`${LAWS[kind][0]} на час`, 7)
  }
}
