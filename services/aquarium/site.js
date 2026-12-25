// Аквариум для сайта: проигрывает снимок, который homebox раз в 20 минут кладёт в публичный homelab-status.
// Сайту нужны пять файлов, site.js, planet.js, shaders.js, models.js и field.js, рядом. Внешних скриптов нет, данные: connect-src https://raw.githubusercontent.com
//
//   import {mount} from './site.js'
//   mount(document.querySelector('#aquarium'), {lang: 'ru'}).catch(() => block.remove())
//
// mount() наполняет root элементами с классами aq-*, цвета и шрифты задаёт сам сайт.
import {river, css} from './field.js'
import {Planet, controls} from './planet.js'
export const SOURCE = 'https://raw.githubusercontent.com/YOUR_GITHUB/homelab-status/aquarium/aquarium.json'
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e }
const WORDS = {
  ru: {field: 'Планета программ: тащи, чтобы повернуть, плюс и минус приближают', near: 'Спуститься на дно', far: 'Вся планета', river: 'Доли родов по времени', list: 'Кто сейчас живёт', past: 'Река родов', pause: 'Остановить', play: 'Продолжить', len: n => `${n} команд`,
    role: {free: 'копирует себя сам', parasite: 'паразит, копируется чужим кодом', thief: 'заставляет чужих копировать себя', social: 'копируется кодом родни', hunter: 'хищник, ест соседей'},
    note: (t, n, b) => `Запись с моего домашнего сервера, ${t}. Живых программ: ${n}, родилось за всё время: ${b}.`},
  en: {field: 'The planet of programs: drag to turn, plus and minus to zoom', near: 'Dive to the seabed', far: 'Whole planet', river: 'Share of each genus over time', list: 'Alive right now', past: 'River of genera', pause: 'Pause', play: 'Resume', len: n => `${n} instructions`,
    role: {free: 'copies itself', parasite: 'parasite, copied by someone else’s code', thief: 'makes others copy it', social: 'copied by its relatives’ code', hunter: 'predator, eats its neighbours'},
    note: (t, n, b) => `Recorded on my home server, ${t}. Programs alive: ${n}, born so far: ${b}.`}}

export async function mount(root, {src = SOURCE, lang = 'ru', species = 6} = {}) {
  const r = await fetch(src); if (!r.ok) throw Error(r.status)
  const d = await r.json(); if (d.schema !== 1) throw Error('schema')
  const w = WORDS[lang], num = x => x.toLocaleString(lang), film = d.film, sp = film.species.map(s => ({...s, name: lang === 'ru' ? s.ru : s.en}))
  const glass = el('div', 'aq-field'), canvas = el('canvas'), stop = el('button', 'aq-pause', w.pause), dive = el('button', 'aq-dive', w.near), side = el('div', 'aq-side'), list = el('ul', 'aq-list'), strip = el('canvas', 'aq-river')
  canvas.setAttribute('role', 'img'); canvas.setAttribute('aria-label', w.field); strip.setAttribute('role', 'img'); strip.setAttribute('aria-label', w.river); stop.type = dive.type = 'button'
  glass.append(canvas, stop, dive)
  for (const s of [...sp].sort((a, b) => b.alive - a.alive).slice(0, species)) {
    const li = el('li'), dot = el('span', 'aq-dot'); dot.style.background = css(s)
    li.append(dot, el('i', 'aq-name', s.name), el('span', 'aq-share', (100 * s.alive / d.world.alive).toFixed(0) + ' %'), el('small', s.role === 'parasite' ? 'aq-pest' : '', `${w.len(s.len)}, ${w.role[s.hunter ? 'hunter' : s.role]}`)); list.append(li)
  }
  const at = new Date(d.at * 1000).toLocaleString(lang, {day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit'})
  side.append(el('h3', '', w.list), list, el('p', 'aq-note', w.note(at, num(d.world.alive), num(d.world.births))))
  root.replaceChildren(glass, side)
  const field = new Planet(canvas); field.drift = true; field.lagoon = d.world.lagoon ?? -1
  canvas.style.touchAction = 'pan-y'; controls(field, {wheel: false, touch: () => { field.drift = false }, click: c => { if (c && !c.bud) { field.chase(c.uid); field.drift = true; name() } }})
  // Дальше камера сама находит, к кому спуститься: чаще к паразиту, если он есть.
  const name = () => { dive.textContent = (field.trip?.z1 ?? field.zoomTo) > .4 ? w.far : w.near }
  dive.onclick = () => { field.drift = true; if ((field.trip?.z1 ?? field.zoomTo) > .4) field.fly(field.front, 0, 2); else { const all = [...field.alive.values()].filter(c => !c.bud), pest = all.filter(c => c.sp.role === 'parasite'), from = pest.length ? pest : all; field.chase(from[Math.random() * from.length | 0].uid) } name() }
  //                                   // без WebGL 2 бросит ошибку: блок лучше убрать
  if (d.history.length > 2) { side.append(el('h3', '', w.past), strip); const draw = () => river(strip, d.history, d.book); draw(); addEventListener('resize', draw) }

  let number, step
  const live = new Map(), read = flat => { for (let i = 0; i < flat.length; i += 4) live.set(number, {uid: number++, start: flat[i], size: flat[i + 1], sp: sp[flat[i + 2]], bud: !!flat[i + 3]}) }
  const restart = () => { live.clear(); number = 0; step = 0; read(film.start); field.sync([...live.values()]) }
  let paused = field.still
  const label = () => { stop.textContent = paused ? w.play : w.pause }
  stop.onclick = () => { paused = !paused; label() }
  restart(); label()
  const timer = setInterval(() => {
    if (!root.isConnected) return clearInterval(timer)
    if (paused || document.hidden || !field.visible) return
    if (step >= film.steps.length) return restart()
    const [dead, born] = film.steps[step++]
    for (const u of dead) live.delete(u)
    read(born); field.sync([...live.values()])
  }, film.step_ms)
  return {data: d, field}
}
