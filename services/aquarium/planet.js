// Планета программ: память мира, свёрнутая в шар. Общая для страницы на homebox и для сайта, без зависимостей и внешних запросов.
//
// Память -> кривая Гильберта -> квадрат 512x512 -> шар (равновеликая октаэдрическая развёртка). Каждая ячейка памяти получает
// одинаковую площадь на планете, соседи остаются соседями. Четверть квадрата это долька планеты от полюса до полюса.
import {SIDE, place, pigment} from './field.js'
import {MODELS} from './models.js'
import * as GL from './shaders.js'

const TAU = Math.PI * 2, R = GL.RADIUS, ROWS = 2048, FOV = .62
const add = (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k], mul = (a, k) => [a[0] * k, a[1] * k, a[2] * k]
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
const norm = a => mul(a, 1 / (Math.hypot(...a) || 1)), mix = (a, b, t) => a + (b - a) * t, clamp = (v, a, b) => Math.min(b, Math.max(a, v)), ease = t => t * t * (3 - 2 * t)
const turn = (v, k, a) => { const c = Math.cos(a), s = Math.sin(a), x = cross(k, v), d = dot(k, v) * (1 - c); return [v[0] * c + x[0] * s + k[0] * d, v[1] * c + x[1] * s + k[1] * d, v[2] * c + x[2] * s + k[2] * d] }

// ---------- квадрат и шар ----------
export function ball(x, y) {
  const u = x / SIDE * 2 - 1, v = y / SIDE * 2 - 1, d = 1 - Math.abs(u) - Math.abs(v), r = 1 - Math.abs(d)
  const phi = r ? ((Math.abs(v) - Math.abs(u)) / r + 1) * Math.PI / 4 : 0, f = r * Math.sqrt(Math.max(0, 2 - r * r))
  return [f * Math.cos(phi) * (u < 0 ? -1 : 1), (1 - r * r) * (d < 0 ? -1 : 1), f * Math.sin(phi) * (v < 0 ? -1 : 1)]
}
export function flat([x, y, z]) {
  const r = Math.sqrt(Math.max(0, 1 - Math.abs(y))), phi = Math.atan2(Math.abs(z), Math.abs(x)) * 2 / Math.PI
  let v = phi * r, u = r - v
  if (y < 0) [u, v] = [1 - v, 1 - u]
  return [((x < 0 ? -u : u) + 1) / 2 * SIDE, ((z < 0 ? -v : v) + 1) / 2 * SIDE].map(k => clamp(k, 0, SIDE - .01))
}
// Рельеф. Тот же целочисленный шум, что в shaders.js: здесь крупные формы, мелочь добавляет текстура.
const EDGE = [[1, 1, 0], [-1, 1, 0], [1, -1, 0], [-1, -1, 0], [1, 0, 1], [-1, 0, 1], [1, 0, -1], [-1, 0, -1], [0, 1, 1], [0, -1, 1], [0, 1, -1], [0, -1, -1], [1, 1, 0], [0, -1, 1], [-1, 1, 0], [0, -1, -1]]
const corner = (i, j, k, x, y, z) => { let h = Math.imul(i, 374761393) + Math.imul(j, 668265263) + Math.imul(k, 1103515245) | 0; h = Math.imul(h ^ h >>> 13, 1274126177); const g = EDGE[(h ^ h >>> 16) & 15]; return g[0] * x + g[1] * y + g[2] * z }
function noise(x, y, z) {
  const i = Math.floor(x), j = Math.floor(y), k = Math.floor(z), f = t => t * t * t * (t * (t * 6 - 15) + 10); x -= i; y -= j; z -= k; const a = f(x), b = f(y), c = f(z), g = (p, q, r) => corner(i + p, j + q, k + r, x - p, y - q, z - r)
  return mix(mix(mix(g(0, 0, 0), g(1, 0, 0), a), mix(g(0, 1, 0), g(1, 1, 0), a), b), mix(mix(g(0, 0, 1), g(1, 0, 1), a), mix(g(0, 1, 1), g(1, 1, 1), a), b), c)
}
export function relief([x, y, z]) {                                  // сколько над морем; под водой ноль
  const n = (k, o) => noise(x * k + o, y * k + o, z * k + o), w = [11, 23, 37].map(o => n(1.7, o) * .45), q = [x * 1.35 + w[0], y * 1.35 + w[1], z * 1.35 + w[2]], g = (k, o) => noise(q[0] * k + o, q[1] * k + o, q[2] * k + o)
  const h = g(1, 0) + .5 * g(2.03, 5) + .25 * g(4.1, 9) + .12 * g(8.3, 3) + .02; if (h <= 0) return 0
  const a = 1 - Math.abs(g(3.1, 17)), b = 1 - Math.abs(g(6.3, 29)); return h * 4 + a * a * a * (.55 + .45 * b * b) * ease(clamp((h - .02) / .38, 0, 1)) * 9
}
const ground = p => mul(p, R + relief(p))

// ---------- тело из кода ----------
const FAMILIES = [   // растения, силуэт снизу вверх: [радиус, высота]; щупальца: [сколько, длина, радиус крепления, высота крепления, подъём, провис]
  {pts: [[.62, 0], [.5, .35], [.5, .95], [.72, 1.4], [.8, 1.55], [.42, 1.5], [.05, 1.15]], arms: [16, 1.25, .72, 1.5, 1.0, .5], lobe: .05},          // актиния
  {pts: [[.02, 1.0], [.10, .95], [.62, .92], [1.02, 1.0], [.92, 1.5], [.5, 1.85], [0, 1.95]], arms: [12, 1.45, .74, 1.0, -.35, .75], lobe: .08, hover: .9},   // медуза, висит над землёй
  {pts: [[.5, 0], [.42, .8], [.5, 1.7], [.64, 2.5], [.56, 2.62], [.38, 2.3], [.3, .9]], arms: [9, .7, .5, 2.4, 1.2, .3], lobe: .13},                 // труба
  {pts: [[.55, 0], [.95, .35], [1.08, .85], [.95, 1.3], [.6, 1.6], [.25, 1.68], [0, 1.6]], arms: [18, .55, .7, 1.25, 1.1, .1], lobe: .2},            // тыква
  {pts: [[.26, 0], [.17, .6], [.25, 1.15], [.85, 1.6], [1.18, 2.05], [.6, 1.55], [.12, 1.4]], arms: [7, .75, .1, 1.4, 1.5, .15], lobe: .42},         // цветок
  {pts: [[.42, 0], [.3, .55], [.86, .95], [.3, 1.45], [.66, 1.85], [.2, 2.35], [.34, 2.75]], arms: [10, .8, .3, 2.7, 1.1, .5], lobe: .2},            // башня из ярусов
  {pts: [[.2, 0], [.14, .7], [.5, 1.2], [.78, 1.75], [.5, 2.3], [.2, 2.75], [0, 3.1]], arms: [8, 2.1, .55, 1.6, .55, 1.0], lobe: .34}]               // паразит
// Звери: хребет от хвоста до морды, [радиус, высота, вперёд]. legs: [пар, размах, толщина, подъём колена], flat: насколько тело шире своей высоты, sway: как извивается.
const BEASTS = [
  {pts: [[.03, .95, -2], [.1, .92, -1.5], [.34, 1, -1], [.47, 1.04, -.45], [.45, 1.08, .1], [.34, 1.2, .6], [.23, 1.5, .95], [.31, 1.74, 1.25], [.1, 1.64, 1.7]], legs: [2, .22, .17, .22], flat: 0, sway: .1},       // четвероногий
  {pts: [[.04, .36, -2.1], [.2, .42, -1.6], [.26, .46, -1.05], [.28, .47, -.5], [.28, .47, .05], [.28, .48, .6], [.27, .52, 1.1], [.31, .6, 1.55], [.12, .56, 1.95]], legs: [5, .62, .07, .34], flat: .25, sway: .16, ribs: 9},   // многоножка
  {pts: [[.02, 1, -1.65], [.46, 1.15, -1.25], [.66, 1.2, -.75], [.42, 1.05, -.25], [.17, .92, 0], [.36, .92, .3], [.38, .92, .62], [.3, .88, .9], [.07, .82, 1.15]], legs: [4, 1.5, .085, 1.15], flat: .12, sway: 0},     // паук
  {pts: [[.03, .12, -1.9], [.15, .17, -1.4], [.23, .25, -.9], [.26, .28, -.4], [.26, .32, .1], [.23, .65, .55], [.21, 1.3, .62], [.3, 1.78, .85], [.1, 1.7, 1.35]], legs: [0, 0, 0, 0], flat: .15, sway: .55, ribs: 14},     // змей
  {pts: [[.03, 1.35, -2], [.12, 1.24, -1.45], [.27, 1.16, -.9], [.44, 1.2, -.4], [.43, 1.36, .05], [.27, 1.66, .4], [.23, 1.96, .65], [.36, 2.12, 1], [.17, 1.98, 1.55]], legs: [1, .2, .2, .3], flat: -.05, sway: .12},      // ящер на двух ногах
  {pts: [[.05, .5, -1.25], [.52, .62, -.95], [.74, .72, -.5], [.78, .74, 0], [.62, .66, .42], [.4, .55, .68], [.36, .5, .9], [.28, .48, 1.12], [.09, .46, 1.35]], legs: [3, .55, .08, .4], flat: .3, sway: 0, ribs: 5},        // жук
  {pts: [[.02, .9, -2.1], [.11, 1.02, -1.5], [.38, 1.16, -.95], [.54, 1.26, -.4], [.46, 1.32, .1], [.21, 1.75, .5], [.15, 2.4, .75], [.22, 2.85, .98], [.09, 2.74, 1.42]], legs: [2, .2, .2, .1], flat: .05, sway: .07},       // длинношеий
  {pts: [[.02, .5, -2.3], [.03, .5, -1.6], [.12, .5, -.95], [.27, .52, -.4], [.34, .55, .1], [.31, .56, .5], [.26, .55, .85], [.2, .53, 1.1], [.07, .5, 1.35]], legs: [0, 0, 0, 0], flat: 2.1, sway: .1, hover: 1.1}]           // скат, летает
const DIGITS = '0123456789abcdefghijklmnopqrstuv'
// Части тела: пара команд «запомнить D» и следующая, см. parts_of в aquarium.c. По два бита на часть.
export function gear(code) {
  let out = 0; const n = Array(8).fill(0)
  for (let i = 0; i + 1 < code.length; i++) if (code[i] === 'f') { const k = DIGITS.indexOf(code[++i]) & 7; n[k] = Math.min(3, n[k] + 1) }
  n.forEach((v, k) => { out |= v << 2 * k }); return out
}
const gearOf = c => c.gear ?? (c.sp.gear ??= gear(c.sp.code || ''))
const scramble = s => { let h = 2166136261; for (const c of String(s)) h = Math.imul(h ^ c.charCodeAt(0), 16777619); h = Math.imul(h ^ h >>> 15, 2246822519); return (h ^ h >>> 13) >>> 0 }
// Род задаёт общий план, команды задают подробности: каких команд сколько, столько у зверя ног, глаз, голов и рогов, а средние по участкам дают
// пропорции. Замена одной команды чуть меняет тело, удвоение куска кода приделывает лишнюю голову, а сильно изменившийся код это уже новый род и новый план.
const ACCENT = [[.10, .62, .60], [.42, .62, .16], [.62, .74, .78], [.16, .34, .80], [.70, .62, .34]]
// Хребет плавной кривой через девять точек: 65 отсчётов [радиус, высота, вперёд] и столько же направлений. Шейдеру остаётся прочитать готовое.
const SPINE = 130
function spine(d) {
  const out = new Float32Array(SPINE * 4), at = k => [d[k * 4], d[k * 4 + 1], d[k * 4 + 2]], point = u => {
    const x = clamp(u, 0, 1) * 8, i = Math.min(7, Math.floor(x)), f = x - i, b = at(i), c = at(i + 1), p = i > 0 ? at(i - 1) : b.map((v, k) => v * 2 - c[k]), q = i < 7 ? at(i + 2) : c.map((v, k) => v * 2 - b[k])
    const o = b.map((v, k) => v + .5 * f * (c[k] - p[k] + f * (2 * p[k] - 5 * v + 4 * c[k] - q[k] + f * (3 * (v - c[k]) + q[k] - p[k])))); o[0] = Math.max(0, o[0]); return o }
  for (let i = 0; i < 65; i++) { const a = point(i / 64 - .012), b = point(i / 64 + .012), x = b[2] - a[2], y = b[1] - a[1], l = Math.hypot(x, y) || 1; out.set(point(i / 64), i * 4); out.set([-y / l, x / l], (65 + i) * 4) }   // поперёк хребта
  return out
}
export function anatomy(sp) {
  const seed = scramble(sp.genus ?? sp.ru?.split(' ')[0] ?? sp.id), pest = sp.role === 'parasite', wild = seed % 100 < 34 && !pest ? 0 : 1, f = pest ? 6 : wild ? (seed >>> 7) % BEASTS.length : (seed >>> 7) % 6, B = !pest && wild ? BEASTS[f] : null, plan = B || FAMILIES[f]
  const code = sp.code ? [...sp.code].map(c => DIGITS.indexOf(c)) : Array.from({length: sp.len || 60}, (_, i) => scramble(seed + ':' + i) % 32), n = code.length, many = Array(32).fill(0); for (const c of code) many[c]++
  const some = (...k) => k.reduce((a, c) => a + many[c], 0), gene = k => { const a = Math.floor(k / 9 * n), b = Math.max(a + 1, Math.floor((k + 1) / 9 * n)); let s = 0; for (let i = a; i < b; i++) s += code[i] / 31; return clamp((s / (b - a) - .42) * 2.2, -1, 1) }
  const c = pigment(sp).map(v => (v / 255) ** 2.2), light = c[1] > .16, alt = c.map(v => light ? v * .22 : Math.min(.8, v * 2.6 + .05)), accent = pest ? [.95, .22, .06] : ACCENT[(seed >>> 13) % 5], out = new Float32Array(GL.GENES * 4), put = (k, ...v) => out.set(v, k * 4)
  const heads = clamp(1 + (some(23, 31) > 3) + (some(23, 31) > 6) + (some(30) > 3), 1, 4), eyes = clamp(some(5) - 2, 1, 6), horn = clamp(Math.floor((some(12, 13, 14) - 3) / 3), 0, 3), pairs = B ? B.legs[0] ? clamp(B.legs[0] + Math.round((some(20, 21, 22) - 5) / 2), 1, 6) : 0 : 0
  const big = B ? .74 * clamp(.8 + (n - 30) / 260, .78, 1.3) : 1, tall = clamp(.72 + (n - 30) / 130, .62, 1.6) * (1 + gene(6) * .18), pts = plan.pts, at = u => { const x = u * (pts.length - 1), i = Math.min(pts.length - 2, Math.floor(x)), t = x - i; return pts[i].map((v, k) => mix(v, pts[i + 1][k], t)) }
  const neck = 1 + gene(5) * .35, tail = 1 + gene(0) * .55 + clamp((some(8, 9, 10, 11) - 8) * .05, -.2, .5); let top = 0, wide = 0
  for (let k = 0; k < 9; k++) {
    const [r, y, x = 0] = B ? pts[k] : at(k / 8), fat = 1 + gene(k) * (B ? .42 : .32); let X = x * (x < -.5 ? tail : 1), Y = B ? y * (k > 5 ? neck : 1) : y * tall
    const v = [r * fat * big, Y * big, X * big]; put(k, ...v, 0); top = Math.max(top, v[1] + (B ? v[0] : 0)); wide = Math.max(wide, Math.abs(v[2]) + v[0] * (B ? .4 : 1.25))
  }
  const [count, len, r, y, up, sag] = plan.arms || [0, 0, 0, 0, 0, 0], hover = (plan.hover || 0) * (1 + gene(2) * .3), layer = pest ? 2 : B ? [4, 3, 1, 0, 0, 3, 2, 1][f] === undefined ? 0 : (seed >>> 17) % 3 ? [4, 3, 4, 0, 0, 3, 2, 1][f] : (seed >>> 19) % 5 : [1, 2, 2, 1, 2, 3][f]
  B ? put(9, plan.ribs ? plan.ribs + Math.round(gene(4) * 3) : 0, plan.ribs ? .09 : 0, plan.flat, 0) : put(9, f === 6 ? 5 : 3 + (seed >>> 5) % 6, plan.lobe * (1 + gene(1) * .5), (seed % 7 - 3) * (f === 5 ? .5 : .16), f)
  B ? put(10, 0, (B.legs[1] || .5) * big * (1 + gene(3) * .3), B.legs[2] * big * (1 + gene(7) * .5), B.legs[3] * big) : put(10, count ? clamp(Math.round(count * (1 + gene(3) * .35)), 3, 20) : 0, len * (1 + gene(4) * .4), r * (1 + gene(4) * .15), y * tall)
  put(11, ...c, up); put(12, ...alt, sag); put(13, n, seed % 1000 / 1000, .8 + (seed >>> 9) % 100 / 250, 0); put(14, hover, B ? clamp(some(27, 28, 29) * 2 - 4, 0, 8) : 0, (seed >>> 3) % 2, B ? heads : 1); put(15, eyes, 0, horn, 0)
  put(16, pairs, big, (B?.sway || 0) * big, B ? 1 : 0); put(17, layer, [2, 2, 2, 1, 1][layer], [3.2, 2.4, 2, 2, 1.4][layer] * (B ? 1 : .7), [1.1, 1, .9, 1, .8][layer]); put(18, (seed >>> 11) % 4, 4 + (seed >>> 21) % 9 + gene(8) * 3, pest ? .5 : (seed >>> 23) % 3 ? .35 : 1.1, sp.alien ? 1 : 0); put(19, ...accent, 0)
  if (!B && count) { wide = Math.max(wide, out[42] + out[41] * .7); top = Math.max(top, out[43] + out[41] * Math.max(0, up) * .6) }
  if (pairs) wide = Math.max(wide, out[41] + .6 * big)
  return {data: out, code, top: top + hover, wide, beast: !!B}
}

// ---------- сетки ----------
const short = (t, A) => new A(Uint8Array.from(atob(t), c => c.charCodeAt(0)).buffer)
const ORGANS = [['spike', 0, 12], ['jaw', 12, 4], ['leaf', 16, 6], ['sail', 22, 2], ['feeler', 27, 4], ['eye', 31, 6]]
function creature(rings, sides, joints, around, round, fine) {       // тело, двадцать щупалец или ног, кольца и модели из Blender одной сеткой
  const v = [], f = [], cut = [0], put = (...a) => v.push(...a, 0, 0, 0, 1, 0, 0, 0), size = () => v.length / 10
  for (let i = 0; i <= rings; i++) for (let j = 0; j <= sides; j++) put(0, i / rings, j / sides)
  for (let i = 0; i < rings; i++) for (let j = 0; j < sides; j++) { const a = i * (sides + 1) + j, b = a + sides + 1; f.push(a, b, a + 1, a + 1, b, b + 1) }
  cut.push(f.length)
  for (let k = 0; k < (fine < 0 ? 10 : 20); k++) {
    const o = size(), W = around + 1; for (let i = 0; i <= joints; i++) for (let j = 0; j <= around; j++) put(k + 1, i / joints, j / around)
    for (let i = 0; i < joints; i++) for (let j = 0; j < around; j++) { const a = o + i * W + j; f.push(a, a + W, a + 1, a + 1, a + W, a + W + 1) }
  }
  cut.push(f.length)
  if (fine < 0) return {v: new Float32Array(v), f: new Uint16Array(f), cut: [...cut, f.length]}   // самые дальние: без частей тела
  for (let k = 24; k < 27; k++) {
    const o = size(); for (let i = 0; i <= round; i++) for (let j = 0; j <= 5; j++) put(k + 21, i / round, j / 5)
    for (let i = 0; i < round; i++) for (let j = 0; j < 5; j++) { const a = o + i * 6 + j; f.push(a, a + 6, a + 1, a + 1, a + 6, a + 7) }
  }
  for (const [name, first, count] of ORGANS) {
    const [p, q] = MODELS[name][fine ? 0 : 1], P = short(p, Int16Array), F = short(q, Uint16Array)
    for (let k = 0; k < count; k++) { const o = size(); for (let i = 0; i < P.length; i += 7) v.push(first + k + 21, 0, 0, P[i] / 8e3, P[i + 1] / 8e3, P[i + 2] / 8e3, P[i + 6] / 8e3, P[i + 3] / 8e3, P[i + 4] / 8e3, P[i + 5] / 8e3); for (const i of F) f.push(o + i) }
  }
  return {v: new Float32Array(v), f: new Uint16Array(f), cut: [...cut, f.length]}   // cut: где кончаются тело, ноги и органы, у каждой части своя программа
}
let globe = null
function land() {                                                     // одна на все поля страницы; четыре доли отдельно, чтобы планета могла расколоться; own: край не перескакивает к соседней доле
  if (globe) return globe
  const M = 112, W = M + 1, v = new Float32Array(W * W * 16), f = new Uint16Array(M * M * 24), S = 40, cut = []; let o = 0
  for (let q = 0; q < 4; q++) {
    const u0 = q & 1, v0 = q >> 1, base = q * W * W
    for (let j = 0; j < W; j++) for (let i = 0; i < W; i++) { const p = ball((u0 + i / M) * SIDE / 2, (v0 + j / M) * SIDE / 2), own = (x, side) => (side ? 1 : -1) * Math.max(1e-6, Math.abs(x)); v.set([own(p[0], u0), p[1], own(p[2], v0), relief(p)], (base + j * W + i) * 4) }
    for (let j = 0; j < M; j++) for (let i = 0; i < M; i++) { const a = base + j * W + i, b = a + W; f.set(u0 === v0 ? [a, b, a + 1, a + 1, b, b + 1] : [a, b, b + 1, a, b + 1, a + 1], o); o += 6 }
    const sx = u0 * 2 - 1, sz = v0 * 2 - 1, p = (side, r, t) => side ? [0, Math.sin(t) * r, Math.cos(t) * r * sz, sx, 0, sz] : [Math.cos(t) * r * sx, Math.sin(t) * r, 0, sx, 0, sz]
    for (const side of [0, 1]) for (let k = 0; k < S; k++) { const a = (k / S - .5) * Math.PI, b = ((k + 1) / S - .5) * Math.PI; cut.push(...p(side, 0, a), ...p(side, 1.004, a), ...p(side, 1.004, b)) }
  }
  return globe = {v, f, cut: new Float32Array(cut)}
}
const STARS = 2600
function stars() {                                                    // яркость по степенному закону: много тусклых, мало ярких
  const v = new Float32Array(STARS * 7), axis = norm([.35, .82, .30])
  for (let i = 0; i < STARS; i++) { let d; do { d = norm([0, 0, 0].map(() => (Math.random() + Math.random() + Math.random()) / 1.5 - 1)) } while (Math.random() < Math.min(.8, Math.abs(dot(d, axis)) * 1.1)); const m = Math.random() ** 7, w = Math.random(), k = .10 + m * 1.9; v.set([...d, .0026 + m * .0105, k * mix(.72, 1, w), k * mix(.82, .86, w), k * mix(1, .68, w)], i * 7) }
  return v
}
const INST = [['pos', 3], ['how', 4], ['life', 4], ['mark', 2], ['gear', 1]], WIDE = 14, SPARKS = 6000, DUST = 14

export class Planet {
  constructor(canvas, {portrait = false, onframe = null, face = 1024} = {}) {
    this.canvas = canvas; this.portrait = portrait; this.onframe = onframe; this.face = Math.min(face, innerWidth < 760 ? 512 : 1024); this.split = this.ice = this.flood = this.gamma = this.night = 0; this.event = {}; this.preview = null
    this.alive = new Map(); this.dying = []; this.rows = new Map(); this.free = Array.from({length: ROWS}, (_, i) => ROWS - 1 - i); this.links = new Map()
    this.still = matchMedia('(prefers-reduced-motion: reduce)').matches
    this.front = norm([.35, .42, .84]); this.head = norm(cross([.9, .3, -.4], this.front)); this.zoom = this.zoomTo = 0; this.shift = [0, 0]; this.shiftTo = [0, 0]; this.spin = [0, 0]; this.trip = null; this.follow = null
    this.winter = this.cold = 0; this.dry = [0, 0, 1]; this.dryOn = false; this.dryNow = 0; this.hit = null; this.lagoon = -1; this.chosen = null; this.step = -1; this.quality = 1; this.slow = 0; this.thrift = 0; this.visible = true
    this.data = new Float32Array(WIDE * 4096); this.sparks = new Float32Array(SPARKS * DUST); this.spark = 0
    const gl = this.gl = canvas.getContext('webgl2', {antialias: portrait, alpha: portrait, premultipliedAlpha: true, powerPreference: 'high-performance'})
    if (!gl) throw Error('webgl2')
    this.setup(); this.t0 = performance.now(); this.last = 0; this.cam = this.pose()
    canvas.addEventListener('webglcontextlost', e => { e.preventDefault(); this.lost = true })
    canvas.addEventListener('webglcontextrestored', () => { this.rows.clear(); this.free = Array.from({length: ROWS}, (_, i) => ROWS - 1 - i); for (const c of this.everyone()) c.row = this.row(c.sp); this.size = null; this.setup(); this.lost = false })
    new IntersectionObserver(e => { this.visible = e[e.length - 1].isIntersecting }).observe(canvas)
    this.loop = this.loop.bind(this); requestAnimationFrame(this.loop)
  }
  *everyone() { yield* this.alive.values(); yield* this.dying }
  now() { return (performance.now() - this.t0) / 1000 + 20 }

  // --- подготовка ---
  // Сборку заказываем сразу для всех, не спрашивая результата: браузер собирает их одновременно. Ждём каждую, только когда она понадобилась.
  order(vert, frag, first = 'a') {
    const gl = this.gl, key = first + vert + frag, old = this.ordered.get(key); if (old) return old
    const prog = gl.createProgram(), parts = [[gl.VERTEX_SHADER, vert], [gl.FRAGMENT_SHADER, frag]].map(([type, src]) => { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); gl.attachShader(prog, s); return s })
    gl.bindAttribLocation(prog, 0, first); gl.linkProgram(prog); const job = {prog, parts}; this.ordered.set(key, job); return job
  }
  program(vert, frag, names, first = 'a') {
    const gl = this.gl, {prog, parts} = this.order(vert, frag, first)
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS) && !gl.isContextLost()) throw Error(parts.map(s => gl.getShaderInfoLog(s)).join(' ') + gl.getProgramInfoLog(prog))
    for (const s of parts) gl.deleteShader(s)
    return {prog, u: Object.fromEntries(('cam eye sun now winter rise reach split ice flood gamma ' + names).split(' ').map(n => [n, gl.getUniformLocation(prog, n)]))}
  }
  // Массив вершин: сетка, шаг и поля; второй набор полей идёт по одному на экземпляр.
  vao(prog, buf, fields, wide, inst, instFields, instWide) {
    const gl = this.gl, v = gl.createVertexArray(); gl.bindVertexArray(v)
    for (const [b, fs, w, d] of [[buf, fields, wide, 0], [inst, instFields, instWide, 1]]) {
      if (!b) continue
      gl.bindBuffer(gl.ARRAY_BUFFER, b); let off = 0
      for (const [n, k] of fs) { const l = gl.getAttribLocation(prog, n); if (l >= 0) { gl.enableVertexAttribArray(l); gl.vertexAttribPointer(l, k, gl.FLOAT, false, w * 4, off * 4); gl.vertexAttribDivisor(l, d) } off += k }
    }
    return v
  }
  store(data, target = this.gl.ARRAY_BUFFER) { const gl = this.gl, b = gl.createBuffer(); gl.bindBuffer(target, b); gl.bufferData(target, data, gl.STATIC_DRAW); return b }
  texture(w, h, inner, format, type, filter, data = null) {
    const gl = this.gl, t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); gl.texImage2D(gl.TEXTURE_2D, 0, inner, w, h, 0, format, type, data)
    for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, filter)
    for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, k, gl.CLAMP_TO_EDGE)
    return t
  }
  // Нарисовать в текстуру один раз: грани куба или слои плитки. steps: проходы [шейдер, имена, что подать из прошлого прохода]; все, кроме последнего, рисуют черновик.
  bake(size, layers, cube, steps) {
    const gl = this.gl, kind = cube ? gl.TEXTURE_CUBE_MAP : gl.TEXTURE_2D_ARRAY, levels = Math.log2(size) + 1 | 0, sharp = gl.getExtension('EXT_texture_filter_anisotropic'), outs = cube ? 2 : 1, wide = cube ? size + 2 : size
    const out = Array.from({length: outs}, () => {
      const t = gl.createTexture(); gl.bindTexture(kind, t); cube ? gl.texStorage2D(kind, levels, gl.RGBA8, size, size) : gl.texStorage3D(kind, levels, gl.RGBA8, size, size, layers)
      gl.texParameteri(kind, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR); gl.texParameteri(kind, gl.TEXTURE_MAG_FILTER, gl.LINEAR); if (!cube) for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(kind, k, gl.REPEAT); if (sharp) gl.texParameterf(kind, sharp.TEXTURE_MAX_ANISOTROPY_EXT, 8); return t })
    const draft = steps.length > 1 ? out.map(() => this.texture(wide, wide, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, gl.NEAREST)) : [], used = new Set()
    const f = gl.createFramebuffer(), b = this.store(new Float32Array([-1, -1, 0, 3, -1, 0, -1, 3, 0])), full = gl.createVertexArray(); gl.bindVertexArray(full); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0)
    gl.disable(gl.BLEND); gl.disable(gl.DEPTH_TEST)
    for (let k = 0; k < layers; k++) steps.forEach((step, n) => {
      const last = n === steps.length - 1, frag = typeof step === 'string' ? step : step[k], p = this.program(GL.FULL_V, frag, 'face size high hills'); used.add(p.prog); gl.useProgram(p.prog)
      for (const i of [0, 1]) { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, last && draft[i] || null) }
      gl.bindFramebuffer(gl.FRAMEBUFFER, f); out.forEach((t, i) => !last ? gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0 + i, gl.TEXTURE_2D, draft[i], 0) : cube ? gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0 + i, gl.TEXTURE_CUBE_MAP_POSITIVE_X + k, t, 0) : gl.framebufferTextureLayer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, t, 0, k))
      const side = last ? size : wide; gl.viewport(0, 0, side, side); gl.drawBuffers(out.map((_, i) => gl.COLOR_ATTACHMENT0 + i)); gl.uniform1i(p.u.face, k); gl.uniform1f(p.u.size, size); gl.uniform1i(p.u.high, 0); gl.uniform1i(p.u.hills, 1); gl.drawArrays(gl.TRIANGLES, 0, 3)
    })
    gl.activeTexture(gl.TEXTURE0); for (const t of out) { gl.bindTexture(kind, t); gl.generateMipmap(kind); t.kind = kind }
    gl.bindVertexArray(null); gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.deleteFramebuffer(f); gl.deleteVertexArray(full); gl.deleteBuffer(b); draft.forEach(t => gl.deleteTexture(t)); used.forEach(p => gl.deleteProgram(p)); return out
  }
  setup() {
    const gl = this.gl; gl.bindVertexArray(null)
    this.hdr = !!gl.getExtension('EXT_color_buffer_float') || !!gl.getExtension('EXT_color_buffer_half_float')
    this.ordered = new Map(); const near = [...GL.SKIN_H, GL.BAKE_SKIN].map(f => [GL.FULL_V, f]).concat(GL.BODY_V.map(v => [v, GL.BODY_F]))
    for (const [v, f, first] of this.portrait ? near : [[GL.FULL_V, GL.LAND_H], [GL.FULL_V, GL.BAKE_SKY], [GL.FULL_V, GL.BAKE_LAND], [GL.LAND_V, GL.LAND_F], ...near, ...GL.BODY_V.map(v => [v, GL.SHADE_F]), [GL.CLOUD_V, GL.CLOUD_F], [GL.CUT_V, GL.CUT_F], [GL.STAR_V, GL.STAR_F, 'star'], [GL.MOON_V, GL.MOON_F], [GL.DUST_V, GL.DUST_F, 'from'], [GL.ARC_V, GL.ARC_F], ...[GL.SKY_F, GL.DOWN_F, GL.UP_F, GL.LOOK_F].map(f => [GL.FULL_V, f])]) this.order(v, f, first);
    [this.hide] = this.bake(this.face > 512 ? 512 : 256, 10, false, [GL.SKIN_H, GL.BAKE_SKIN])
    this.body = GL.BODY_V.map(v => this.program(v, GL.BODY_F, 'genes spine code chosen step_ hide lamp dusk shaded flatness portrait')); this.spine = this.texture(SPINE, ROWS, gl.RGBA32F, gl.RGBA, gl.FLOAT, gl.NEAREST)
    this.genes = this.texture(GL.GENES, ROWS, gl.RGBA32F, gl.RGBA, gl.FLOAT, gl.NEAREST); this.code = this.texture(256, ROWS, gl.R8UI, gl.RED_INTEGER, gl.UNSIGNED_BYTE, gl.NEAREST)
    this.dusk = this.texture(1536, 1536, gl.DEPTH_COMPONENT24, gl.DEPTH_COMPONENT, gl.UNSIGNED_INT, gl.LINEAR); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE)
    this.inst = [0, 1, 2].map(() => gl.createBuffer())
    const kinds = [[44, 28, 9, 7, 24, 1], [18, 12, 5, 4, 8, 0], [11, 8, 3, 3, 0, -1]].map(k => { const m = creature(...k); return {cut: m.cut, v: this.store(m.v), f: (gl.bindVertexArray(null), this.store(m.f, gl.ELEMENT_ARRAY_BUFFER))} })
    const join = (m, progs, inst) => progs.map((p, i) => { const v = this.vao(p.prog, m.v, [['a', 3], ['b', 4], ['m', 3]], 10, inst, INST, WIDE); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, m.f); gl.bindVertexArray(null); return {v, from: m.cut[i] * 2, n: m.cut[i + 1] - m.cut[i]} })
    this.mesh = kinds.map((m, i) => join(m, this.body, this.inst[i]))
    if (this.portrait) return
    this.shadow = GL.BODY_V.map(v => this.program(v, GL.SHADE_F, 'genes spine chosen lamp flatness')); this.shadowMesh = [0, 1].map(i => join(kinds[1], this.shadow, this.inst[i]))
    this.duskF = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, this.duskF); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, this.dusk, 0); gl.drawBuffers([gl.NONE]); gl.readBuffer(gl.NONE); gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    [this.ground, this.slope] = this.bake(this.face, 6, true, [GL.LAND_H, GL.BAKE_LAND]); [this.space, this.clouds] = this.bake(this.face, 6, true, [GL.BAKE_SKY])
    this.land = this.program(GL.LAND_V, GL.LAND_F, 'map dry hit dryAt hitAt lagoon me ground slope clouds hide lamp dusk shaded'); const g = land(), B = this.store(g.v), F = this.store(g.f, gl.ELEMENT_ARRAY_BUFFER), shell = prog => { const v = this.vao(prog, B, [['a', 3], ['hill', 1]], 4); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, F); gl.bindVertexArray(null); return v }
    this.landV = shell(this.land.prog); this.landN = g.f.length; this.cloud = this.program(GL.CLOUD_V, GL.CLOUD_F, 'clouds'); this.cloudV = shell(this.cloud.prog)
    this.cutP = this.program(GL.CUT_V, GL.CUT_F, ''); this.cutV = this.vao(this.cutP.prog, this.store(g.cut), [['a', 3], ['nn', 3]], 6); this.cutN = g.cut.length / 6
    this.map = this.texture(512, 512, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, gl.LINEAR); this.mapDirty = true
    this.star = this.program(GL.STAR_V, GL.STAR_F, 'px', 'star'); this.starV = this.vao(this.star.prog, this.store(stars()), [['star', 4], ['tone', 3]], 7)
    this.moon = this.program(GL.MOON_V, GL.MOON_F, 'moon right top'); this.moonV = this.vao(this.moon.prog, this.store(new Float32Array([-1, -1, 0, 1, -1, 0, -1, 1, 0, 1, 1, 0])), [['a', 3]], 3)
    this.dust = this.program(GL.DUST_V, GL.DUST_F, 'right top px', 'from'); this.dustB = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, this.dustB)
    for (let i = 0; i < 260; i++) this.sparks.set([Math.random(), Math.random(), Math.random(), 0, 0, 0, .75, .80, .70, .06 + Math.random() * .10, 0, 1, 0, Math.random()], i * DUST)
    gl.bufferData(gl.ARRAY_BUFFER, this.sparks, gl.DYNAMIC_DRAW); this.dustV = this.vao(this.dust.prog, this.dustB, [['from', 3], ['to', 3], ['tone', 4], ['time', 4]], DUST)
    this.arc = this.program(GL.ARC_V, GL.ARC_F, 'right'); this.arcB = gl.createBuffer(); const strip = []; for (let i = 0; i <= 28; i++) strip.push(i / 28, -1, i / 28, 1)
    this.arcV = this.vao(this.arc.prog, this.store(new Float32Array(strip)), [['a', 2]], 2, this.arcB, [['from', 3], ['to', 3], ['on', 2]], 8)
    this.sky = this.program(GL.FULL_V, GL.SKY_F, 'back space'); this.down = this.program(GL.FULL_V, GL.DOWN_F, 'src px first'); this.up = this.program(GL.FULL_V, GL.UP_F, 'src px'); this.look = this.program(GL.FULL_V, GL.LOOK_F, 'src glow flash px crisp')
    this.fullV = this.vao(this.look.prog, this.store(new Float32Array([-1, -1, 0, 3, -1, 0, -1, 3, 0])), [['a', 3]], 3); gl.bindVertexArray(null)
  }
  targets(w, h) {
    const gl = this.gl, inner = this.hdr ? gl.RGBA16F : gl.RGBA8, type = this.hdr ? gl.HALF_FLOAT : gl.UNSIGNED_BYTE, multi = Math.min(4, gl.getParameter(gl.MAX_SAMPLES))
    for (const t of this.junk || []) t()
    this.junk = []; this.size = [w, h, multi]
    const frame = (...att) => { const f = gl.createFramebuffer(); gl.bindFramebuffer(gl.FRAMEBUFFER, f); for (const [p, o, rb] of att) rb ? gl.framebufferRenderbuffer(gl.FRAMEBUFFER, p, gl.RENDERBUFFER, o) : gl.framebufferTexture2D(gl.FRAMEBUFFER, p, gl.TEXTURE_2D, o, 0); this.junk.push(() => { gl.deleteFramebuffer(f); for (const [, o, rb] of att) rb ? gl.deleteRenderbuffer(o) : gl.deleteTexture(o) }); return f }
    const rb = format => { const b = gl.createRenderbuffer(); gl.bindRenderbuffer(gl.RENDERBUFFER, b); gl.renderbufferStorageMultisample(gl.RENDERBUFFER, multi, format, w, h); return b }
    this.shot = this.texture(w, h, inner, gl.RGBA, type, gl.LINEAR)
    this.flatF = frame([gl.COLOR_ATTACHMENT0, this.shot], ...(multi ? [] : [[gl.DEPTH_ATTACHMENT, (() => { const b = gl.createRenderbuffer(); gl.bindRenderbuffer(gl.RENDERBUFFER, b); gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT24, w, h); return b })(), 1]]))
    this.multiF = multi ? frame([gl.COLOR_ATTACHMENT0, rb(inner), 1], [gl.DEPTH_ATTACHMENT, rb(gl.DEPTH_COMPONENT24), 1]) : null
    this.glow = []; for (let i = 0, a = w, b = h; i < 5; i++) { a = Math.max(2, a >> 1); b = Math.max(2, b >> 1); const t = this.texture(a, b, inner, gl.RGBA, type, gl.LINEAR); this.glow.push({t, w: a, h: b, f: frame([gl.COLOR_ATTACHMENT0, t])}) }
  }

  // --- население ---
  row(sp) {
    let r = this.rows.get(sp.id)
    if (r && r.role === sp.role && r.alien === sp.alien) return r.n
    if (!r) {
      if (!this.free.length) { const used = new Set([...this.everyone()].map(c => c.row)); for (const [id, x] of this.rows) if (!used.has(x.n)) { this.rows.delete(id); this.free.push(x.n) } }
      if (!this.free.length) return 0
      this.rows.set(sp.id, r = {n: this.free.pop()})
    }
    r.role = sp.role; r.alien = sp.alien; const gl = this.gl, b = anatomy(sp), line = new Uint8Array(256); line.set(b.code.slice(0, 256))
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1)
    gl.bindTexture(gl.TEXTURE_2D, this.genes); gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, r.n, GL.GENES, 1, gl.RGBA, gl.FLOAT, b.data)
    gl.bindTexture(gl.TEXTURE_2D, this.spine); gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, r.n, SPINE, 1, gl.RGBA, gl.FLOAT, spine(b.data))
    gl.bindTexture(gl.TEXTURE_2D, this.code); gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, r.n, 256, 1, gl.RED_INTEGER, gl.UNSIGNED_BYTE, line)
    return r.n
  }
  settle(c) {
    let x = 0, y = 0; for (let i = 0; i < c.size; i++) { const p = place[c.start + i]; x += p % SIDE + .5; y += (p / SIDE | 0) + .5 }
    c.sq = [x / c.size, y / c.size]; c.dir = ball(...c.sq); c.pos = ground(c.dir); c.r = Math.sqrt(c.size / Math.PI) * 1.12; c.yaw = Math.random() * TAU; c.seed = Math.random(); return c
  }
  born(c, quiet) {
    const t = this.now(); c = this.settle({...c, row: this.row(c.sp), t: quiet || this.still ? 0 : t + Math.random() * .9, end: 0})
    // Споры летят от матери к детёнышу. Мать та, что держала это место зародышем.
    const bud = !c.bud && this.buds?.get(c.start), mother = bud && this.alive.get(bud)
    if (mother && !quiet && !this.still && this.close(c)) { c.t += .5; const rgb = [.97, .98, .97]; for (let i = 0; i < 3; i++) this.puff(mother.pos, c.pos, rgb, .5 - i * .1, c.t - .75 + i * .05, .8, 2) }
    if (bud) { c.mother = bud; const m = this.alive.get(bud); if (m) m.child = c.uid }
    this.alive.set(c.uid, c); this.mapDirty = true
  }
  // Переполз: летит дугой на новое место. Бросок хищника: рывок к добыче и обратно.
  shift1(a, c) {
    const old = {pos: a.pos, dir: a.dir}, yaw = a.yaw, seed = a.seed; Object.assign(a, {start: c.start, size: c.size}); this.settle(a); a.yaw = yaw; a.seed = seed; this.mapDirty = true
    if (!this.still) { a.slide = {...old, to: a.pos, dirTo: a.dir, t: this.now(), dur: .5 + Math.min(.7, Math.hypot(...add(a.pos, old.pos, -1)) * .015)}; a.pos = old.pos; a.dir = old.dir }
  }
  bite(hunter, prey) {
    const a = this.alive.get(hunter) || this.dying.find(c => c.uid === hunter), b = this.alive.get(prey) || this.dying.find(c => c.uid === prey); if (!a || !b || this.still) return
    a.lunge = {to: b.pos, t: this.now()}; if (b.end) b.end = this.now() + .3; if (a.end) a.end = this.now() + .6
    if (this.close(a)) for (let i = 0; i < 12; i++) this.puff(add(b.pos, b.dir, 4), mul(norm(add([Math.random() - .5, Math.random() - .5, Math.random() - .5], b.dir, .3)), 6 + Math.random() * 9), [.25, .32, .34], .25 + Math.random() * .5, this.now() + .3, .8 + Math.random() * .6, 3)
  }
  travel(c, t) {
    const S = c.slide, L = c.lunge
    if (S) { const q = clamp((t - S.t) / S.dur, 0, 1), e = ease(q), way = add(S.to, S.pos, -1); c.dir = norm(add(mul(S.dir, 1 - e), S.dirTo, e)); c.pos = mul(c.dir, mix(Math.hypot(...S.pos), Math.hypot(...S.to), e) + Math.sin(Math.PI * q) * Math.min(9, Math.hypot(...way) * .3)); if (q >= 1) { c.pos = S.to; c.dir = S.dirTo; c.slide = null } }
    if (L) { const q = clamp((t - L.t) / .7, 0, 1), k = Math.sin(Math.PI * Math.sqrt(q)) * .72; c.at = add(add(c.pos, add(L.to, c.pos, -1), k), c.dir, k * 5); if (q >= 1) c.lunge = c.at = null } else c.at = null
  }
  dead(uid) {
    const c = this.alive.get(uid); if (!c) return
    this.alive.delete(uid); this.mapDirty = true; let t = this.still ? 1 : this.now() + (c.bud ? 0 : Math.random() * .8)
    if (this.hit && !this.still) { const d = Math.hypot(c.sq[0] - this.hit.x, c.sq[1] - this.hit.y); if (d < this.hit.r + 4 && this.now() < this.hit.t + 4) t = Math.max(this.now(), this.hit.t + d / 90) }
    c.end = t; this.dying.push(c)
    if (!this.still && !c.bud && this.close(c)) { const rgb = [.95, .98, .98]; for (let i = 0; i < 3; i++) this.puff(add(c.pos, [Math.random() - .5, Math.random() - .5, Math.random() - .5], 4), [0, 0, 0], rgb, .35 + Math.random() * .75, t + Math.random() * .7, 2.4 + Math.random() * 2, 1) }
  }
  close(c) { return this.zoom > .5 && Math.hypot(...add(c.pos, this.cam.eye, -1)) < 90 }
  puff(from, to, rgb, size, t, dur, kind) { const o = (900 + this.spark++ % (SPARKS - 900)); this.sparks.set([...from, ...to, ...rgb, size, t, dur, kind, Math.random()], o * DUST); this.sparkDirty = true }
  // Полный список живых: сами находим, кто родился и кто умер. Если мир убежал далеко вперёд, показываем сразу, без вспышек.
  sync(list) {
    const seen = new Set(); let fresh = 0, old = this.alive.size
    for (const c of list) { seen.add(c.uid); if (!this.alive.has(c.uid)) fresh++ }
    const quiet = !old || fresh > list.length * .6
    this.buds = new Map(); for (const c of this.alive.values()) if (c.bud) this.buds.set(c.start, c.of)
    for (const uid of [...this.alive.keys()]) if (!seen.has(uid)) this.dead(uid)
    if (quiet) this.dying = []
    for (const c of list) { const a = this.alive.get(c.uid); if (a) { if (a.sp.role !== c.sp.role || a.sp.alien !== c.sp.alien) this.row(c.sp); a.sp = c.sp; if (a.start !== c.start && !c.bud) this.shift1(a, c) } else this.born(c, quiet) }
  }
  // Кто сейчас исполняет чужой код: пары [паразит, хозяин]
  attach(pairs) { const t = this.now(); for (const [a, b] of pairs) { const k = a + ':' + b, l = this.links.get(k); if (l) l.until = t + 1.6; else if (this.alive.has(a) && this.alive.has(b)) this.links.set(k, {a: this.alive.get(a), b: this.alive.get(b), on: 0, until: t + 1.6, seed: Math.random()}) } }
  meteor(x, y, r = 70) {
    const t = this.now() + (this.still ? 0 : 1.25), dir = ball(x, y), P = ground(dir), sky = add(add(P, dir, 150), norm(cross(dir, [.2, .7, .5])), 90); this.hit = {x, y, r, t, P, sky, dir}
    if (this.still) return
    for (let i = 0; i < 160; i++) { const q = norm(add(add([Math.random() - .5, Math.random() - .5, Math.random() - .5], dir, .55), [0, 0, 0])); this.puff(P, mul(q, 14 + Math.random() * 46), [.12, .18, .19], .4 + Math.random() * 1.1, t + Math.random() * .12, 1.3 + Math.random() * 2.2, 3) }
    for (let i = 0; i < 90; i++) { const q = i / 90, p = sky.map((v, k) => mix(v, P[k], q)); this.puff(p, mul([Math.random() - .5, Math.random() - .5, Math.random() - .5], 7), [1, 1, 1], .8 + Math.random() * 1.1, t - 1.25 * (1 - q), .9 + Math.random() * .7, 3) }
  }
  drought(d) { if (d) this.dry = [d.x, d.y, d.r]; this.dryOn = !!d }
  choose(id) { this.chosen = id }

  // --- камера ---
  // zoom: 0 вся планета, 1 на дне среди существ. Чем ближе, тем сильнее камера ложится к горизонту.
  pose() {
    const z = this.zoom, f = this.front, dist = Math.exp(mix(Math.log(R * 4.05 * Math.max(1, .92 / Math.min(1.3, this.aspect || 1))), Math.log(30), z)), low = ease(clamp((z - .3) / .7, 0, 1)), pitch = mix(Math.PI / 2, .36, low)
    const base = mul(f, (R + relief(f) + 5) * ease(clamp(z * 1.6, 0, 1))), back = add(mul(f, Math.sin(pitch)), this.head, -Math.cos(pitch)); let eye = add(base, back, dist)
    const e = norm(eye), floor = R + relief(e) + 9, L = Math.hypot(...eye); if (L < floor) eye = mul(e, floor)
    const fwd = norm(add(base, eye, -1)), up0 = norm(add(mul(this.head, Math.sin(pitch)), f, Math.cos(pitch))), right = norm(cross(fwd, up0)), up = cross(right, fwd)
    return {eye, fwd, right, up, dist: Math.hypot(...add(base, eye, -1))}
  }
  matrix({eye, fwd, right, up}, w, h) {
    const n = 1.5, f = 1200, t = 1 / Math.tan(FOV / 2), s = w / h, k = [t / s, t], v = [right, up, mul(fwd, -1)], m = new Float32Array(16)
    for (let c = 0; c < 4; c++) { const x = c < 3 ? v.map(a => a[c]) : v.map(a => -dot(a, eye)); m[c * 4] = x[0] * k[0] - x[2] * this.shift[0]; m[c * 4 + 1] = x[1] * k[1] - x[2] * this.shift[1]; m[c * 4 + 2] = -(f + n) / (f - n) * x[2] - (c === 3 ? 2 * f * n / (f - n) : 0); m[c * 4 + 3] = -x[2] }
    return m
  }
  move(dx, dy) { const s = cross(this.head, this.front), ax = add(mul(this.head, dx), s, dy), a = Math.hypot(...ax); if (a < 1e-7) return; const k = mul(ax, 1 / a); this.front = norm(turn(this.front, k, a)); this.head = turn(this.head, k, a); this.head = norm(add(this.head, this.front, -dot(this.head, this.front))) }
  twist(a) { this.head = norm(turn(this.head, this.front, a)) }
  // Перелёт к точке: по большому кругу, с подъёмом посередине, если далеко.
  fly(dir, zoom, dur = 3) {
    const far = Math.acos(clamp(dot(this.front, dir), -1, 1)); this.follow = null; this.spin = [0, 0]
    if (this.still) dur = .01
    this.trip = {from: this.front, head: this.head, to: norm(dir), far, z0: this.zoom, z1: zoom, t: performance.now() / 1000, dur: dur * (.7 + far * .35), hop: Math.min(.5, far * .3) * Math.min(this.zoom, zoom)}
  }
  chase(uid, zoom = .9, dur = 2.6) { const c = this.alive.get(uid); if (!c) return false; this.fly(c.dir, zoom, dur); this.follow = uid; return true }
  steer(dt) {
    const T = this.trip, now = performance.now() / 1000
    if (T) {
      const q = clamp((now - T.t) / T.dur, 0, 1), e = q * q * q * (q * (q * 6 - 15) + 10), ax = cross(T.from, T.to), a = T.far
      const k = Math.hypot(...ax) > 1e-5 ? norm(ax) : T.head; this.front = norm(turn(T.from, k, a * e)); const h = turn(T.head, k, a * e); this.head = norm(add(h, this.front, -dot(h, this.front)))
      this.zoom = this.zoomTo = mix(T.z0, T.z1, e) - T.hop * Math.sin(Math.PI * e); if (q >= 1) this.trip = null
    } else {
      this.zoom += (this.zoomTo - this.zoom) * (1 - Math.exp(-dt * 7)); this.move(this.spin[0] * dt, this.spin[1] * dt); this.spin = this.spin.map(v => v * Math.exp(-dt * 3.5))
      if (this.drift && !this.still) { this.zoom > .45 ? this.twist(dt * .04) : this.move(dt * .028, 0) }
    }
    for (const i of [0, 1]) this.shift[i] += (this.shiftTo[i] - this.shift[i]) * (1 - Math.exp(-dt * 5))
  }
  project(p) { const m = this.view; if (!m) return null; const w = m[3] * p[0] + m[7] * p[1] + m[11] * p[2] + m[15]; if (w < 1) return null; return [(m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12]) / w * .5 + .5, .5 - (m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13]) / w * .5, w] }
  // Точка планеты под курсором, в координатах квадрата; null мимо.
  spot(ev) {
    const b = this.canvas.getBoundingClientRect(), p = this.cam, x = (ev.clientX - b.left) / b.width * 2 - 1, y = 1 - (ev.clientY - b.top) / b.height * 2, k = Math.tan(FOV / 2)
    const d = norm(add(add(p.fwd, p.right, (x - this.shift[0]) * k * b.width / b.height), p.up, (y - this.shift[1]) * k)), h = dot(p.eye, d), q = h * h - dot(p.eye, p.eye) + (R + 4) ** 2
    if (q < 0 || -h - Math.sqrt(q) < 0) return null
    return flat(norm(add(p.eye, d, -h - Math.sqrt(q))))
  }
  pick(ev) {
    const b = this.canvas.getBoundingClientRect(), x = ev.clientX - b.left, y = ev.clientY - b.top, k = b.height / 2 / Math.tan(FOV / 2), e = this.cam.eye; let best = null, low = 1e9
    for (const c of this.alive.values()) {
      if (dot(c.dir, e) < R * .985) continue
      const s = this.project(add(c.pos, c.dir, c.r * .9)); if (!s) continue
      const r = Math.max(9, c.r * 1.25 * k / s[2]), d = Math.hypot(s[0] * b.width - x, s[1] * b.height - y) / r; if (d < 1 && d + s[2] * .004 < low) { low = d + s[2] * .004; best = c }
    }
    return best
  }

  // --- кадр ---
  loop(ms) {
    requestAnimationFrame(this.loop)
    if (!this.visible || this.lost || document.hidden) { this.last = 0; return }
    if (ms - (this.last || 0) < 22) return                            // 30-45 кадров в секунду хватает; порог с запасом, иначе кадр в 28 мс ждал бы ещё один такой же
    const gap = this.last ? ms - this.last : 33; this.last = ms
    // Слабая видеокарта: сначала упрощаем дальних существ, потом чуть снижаем чёткость, но не до пикселей. Стало легко: возвращаем.
    this.slow = this.slow * .95 + (gap > 48 ? 1 : 0) * .05
    if (this.slow > .6) { this.slow = .3; if (this.thrift < 1) this.thrift = 1; else this.quality = Math.max(.8, this.quality * .9); this.calmAt = ms }
    else if (this.slow < .05 && this.quality < 1 && ms - (this.calmAt || 0) > 15000) { this.quality = Math.min(1, this.quality / .9); this.calmAt = ms }
    this.draw(Math.min(.1, gap / 1000))
  }
  common(p, view, eye, sun, t) { const gl = this.gl; gl.useProgram(p.prog); gl.uniformMatrix4fv(p.u.cam, false, view); gl.uniform3fv(p.u.eye, eye); gl.uniform3fv(p.u.sun, sun); gl.uniform1f(p.u.now, t); gl.uniform1f(p.u.winter, this.cold); gl.uniform1f(p.u.split, this.split * 17); gl.uniform1f(p.u.ice, this.ice); gl.uniform1f(p.u.flood, this.flood); gl.uniform1f(p.u.gamma, this.gamma); gl.uniform1f(p.u.reach, this.cam?.dist || 1); gl.uniform1f(p.u.rise, this.portrait ? 1 : ease(clamp((this.zoom - .5) / .32, 0, 1))) }
  bind(...list) { const gl = this.gl; list.forEach(([u, t], i) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(t.kind || gl.TEXTURE_2D, t); gl.uniform1i(u, i) }); gl.activeTexture(gl.TEXTURE0) }
  put(d, o, c) { d.set([...(c.at || c.pos), c.yaw, c.uid && c.uid === this.beast ? c.r * 2.4 : c.r, c.row, c.seed, c.t, c.end, c.bud ? 1 : 0, c.dryness || 0, this.follow ? +(c.uid === this.follow) : +(this.chosen === c.sp.id), this.mineIs(c) ? 1 : 0, gearOf(c)], o * WIDE) }
  crowd(eye) {                                                        // ближних рисуем подробно, дальних просто, за горизонтом никого
    const t = this.now(), lists = [[], [], []]; this.dying = this.dying.filter(c => t - c.end < 1.5); const L = Math.hypot(...eye), edge = Math.min(.96, R / L) - .19
    for (const c of this.everyone()) {
      if (c.t > t + .01) continue
      if (c.slide || c.lunge) this.travel(c, t)
      if (dot(c.dir, eye) / L < edge) continue
      const d = Math.hypot(...add(c.pos, eye, -1)), wet = this.dryNow > .01 && Math.hypot(c.sq[0] - this.dry[0], c.sq[1] - this.dry[1]) < this.dry[2] ? this.dryNow : 0; c.dryness = wet; const big = c.uid === this.beast || c.uid === this.follow; lists[big || d < (this.thrift ? 55 : 80) && lists[0].length < (this.thrift ? 40 : 90) ? 0 : d > (this.thrift ? 200 : 330) ? 2 : 1].push(c)
    }
    const gl = this.gl
    return lists.map((l, i) => { if (this.data.length < l.length * WIDE) this.data = new Float32Array(l.length * WIDE * 2); l.forEach((c, k) => this.put(this.data, k, c)); gl.bindBuffer(gl.ARRAY_BUFFER, this.inst[i]); gl.bufferData(gl.ARRAY_BUFFER, this.data.subarray(0, l.length * WIDE), gl.DYNAMIC_DRAW); return l.length })
  }
  carpet() {                                                          // мягкая тень под существами; красный канал: здесь живёт главный род, ночью там огни
    const c = this.paper ||= Object.assign(document.createElement('canvas'), {width: 512, height: 512}), g = c.getContext('2d', {willReadFrequently: true}), gl = this.gl; g.clearRect(0, 0, 512, 512)
    for (const a of this.alive.values()) { if (a.bud) continue; g.fillStyle = this.mineIs(a) ? 'rgb(255 0 0 / .8)' : 'rgb(0 0 0 / .8)'; g.beginPath(); g.arc(a.sq[0], a.sq[1], a.r * .62, 0, 7); g.fill() }
    gl.bindTexture(gl.TEXTURE_2D, this.map); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, c); gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false); this.mapDirty = false; this.mapAt = this.now()
  }
  mineIs(c) { return this.clan ? c.sp.mine === this.clan : !!c.sp.mine }
  bodies(view, eye, sun, t, counts) {
    const gl = this.gl; this.body.forEach((p, part) => {
      const u = p.u; this.common(p, view, eye, sun, t); this.bind([u.genes, this.genes], [u.code, this.code], [u.hide, this.hide], [u.dusk, this.dusk], [u.spine, this.spine]); gl.uniform1f(u.chosen, this.chosen && !this.follow ? 1 : 0); gl.uniform2f(u.step_, 0, this.step)
      gl.uniform1f(u.flatness, this.portrait ? 1 : 0); gl.uniform1f(u.portrait, this.portrait ? 1 : 0); gl.uniform1f(u.shaded, this.lamp ? 1 : 0); gl.uniformMatrix4fv(u.lamp, false, this.lamp || view); this.herd(this.mesh, part, counts)
    })
  }
  herd(mesh, part, counts, most = 4096) { const gl = this.gl; mesh.forEach((m, i) => { const {v, from, n} = m[part], k = Math.min(counts[i], most); if (!k || !n) return; gl.bindVertexArray(v); gl.drawElementsInstanced(gl.TRIANGLES, n, gl.UNSIGNED_SHORT, from, k) }) }
  // Тени: тот же мир глазами солнца, только вокруг места, куда смотрит камера.
  shade(eye, sun, t, counts) {
    this.lamp = null; if (this.zoom < .52 || this.thrift > 1) return
    const gl = this.gl, S = 60, f = this.front, mid = add(mul(f, R + relief(f) + 3), norm(add(f, eye, -1 / Math.hypot(...eye))), 0), x = norm(cross(Math.abs(sun[1]) > .9 ? [1, 0, 0] : [0, 1, 0], sun)), y = cross(sun, x), m = new Float32Array(16), o = [x.map(v => v / S), y.map(v => v / S), sun.map(v => -v / 90)]
    for (let c = 0; c < 3; c++) for (let r = 0; r < 3; r++) m[c * 4 + r] = o[r][c]; for (let r = 0; r < 3; r++) m[12 + r] = -dot(o[r], mid); m[15] = 1; this.lamp = m
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.duskF); gl.viewport(0, 0, 1536, 1536); gl.depthMask(true); gl.enable(gl.DEPTH_TEST); gl.disable(gl.BLEND); gl.clearDepth(1); gl.clear(gl.DEPTH_BUFFER_BIT)
    this.shadow.forEach((p, part) => { this.common(p, m, eye, sun, t); this.bind([p.u.genes, this.genes], [p.u.spine, this.spine]); gl.uniform1f(p.u.chosen, 0); gl.uniform1f(p.u.flatness, 0); gl.uniformMatrix4fv(p.u.lamp, false, m); this.herd(this.shadowMesh, part, counts, 260) })
  }
  // Большие события плавно накатываются: сервер присылает, где они сейчас, меню может показать их на пробу.
  weather(dt) { const want = this.preview || this.event; for (const [k, speed] of [['split', 1.1], ['ice', .8], ['flood', .8], ['gamma', 1.5], ['night', 1.2]]) { const d = (want[k] || 0) - this[k]; this[k] = Math.abs(d) < .0005 || this.still ? want[k] || 0 : this[k] + d * (1 - Math.exp(-dt * speed * (this.preview ? 2 : 1))) } }
  draw(dt) {
    const gl = this.gl, box = this.canvas.getBoundingClientRect(); if (!box.width || !box.height) return
    if (this.portrait) return this.pose1(box)
    const real = this.now(), t = this.still ? 30 : real, k = Math.min(Math.min(2, devicePixelRatio || 1), Math.sqrt(2.6e6 / (box.width * box.height))) * this.quality, w = Math.max(2, Math.round(box.width * k)), h = Math.max(2, Math.round(box.height * k))
    if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h }
    if (!this.size || this.size[0] !== w || this.size[1] !== h) this.targets(w, h)
    this.aspect = w / h
    if (this.follow && !this.trip) { const c = this.alive.get(this.follow); if (c) { const ax = cross(this.front, c.dir), a = Math.hypot(...ax); if (a > 1e-4) { const q = norm(ax), s = a * (1 - Math.exp(-dt * 3)); this.front = norm(turn(this.front, q, s)); const e = turn(this.head, q, s); this.head = norm(add(e, this.front, -dot(e, this.front))) } } }
    this.steer(dt); this.weather(dt); this.dryNow += ((this.dryOn ? 1 : 0) - this.dryNow) * .05; this.cold += (this.winter - this.cold) * .04
    const cam = this.cam = this.pose(), view = this.view = this.matrix(cam, w, h), {eye, right, up, fwd} = cam, low = ease(clamp(this.zoom, 0, 1)), day = norm(add(add(mul(right, mix(-.80, -.62, low)), up, mix(.42, .55, low)), fwd, mix(-.46, .10, low))), sun = this.night < .001 ? day : norm(add(add(day, fwd, this.night * 1.9), right, -this.night * .3))   // night: солнце уходит за планету
    const counts = this.crowd(eye); if (this.mapDirty && !(this.now() - this.mapAt < .4)) this.carpet()
    this.shade(eye, sun, t, counts)
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.multiF || this.flatF); gl.viewport(0, 0, w, h); gl.disable(gl.BLEND); gl.depthMask(true); gl.clearDepth(1); gl.clear(gl.DEPTH_BUFFER_BIT)
    const px = h / Math.tan(FOV / 2) / 2, moon = add(add(add(eye, fwd, 700), right, 700 * (.27 * Math.min(1.7, w / h) - this.shift[0] * .3) + 60 * Math.sin(t * .004)), up, 150), H = this.hit, since = H ? real - H.t : -1, u = this.land.u
    gl.disable(gl.DEPTH_TEST); gl.depthMask(false); this.common(this.sky, view, eye, sun, t); this.bind([this.sky.u.space, this.space]); gl.uniformMatrix4fv(this.sky.u.back, false, invert(view)); gl.bindVertexArray(this.fullV); gl.drawArrays(gl.TRIANGLES, 0, 3)
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE); this.common(this.star, view, eye, sun, t); gl.uniform1f(this.star.u.px, px * 2); gl.bindVertexArray(this.starV); gl.drawArrays(gl.POINTS, 0, STARS)
    gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); this.common(this.moon, view, eye, sun, t); gl.uniform3fv(this.moon.u.moon, moon); gl.uniform3fv(this.moon.u.right, right); gl.uniform3fv(this.moon.u.top, up); gl.bindVertexArray(this.moonV); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
    gl.disable(gl.BLEND); gl.enable(gl.DEPTH_TEST); gl.depthMask(true)
    this.common(this.land, view, eye, sun, t); this.bind([u.map, this.map], [u.ground, this.ground], [u.slope, this.slope], [u.clouds, this.clouds], [u.hide, this.hide], [u.dusk, this.dusk]); gl.uniform1f(u.shaded, this.lamp ? 1 : 0); gl.uniformMatrix4fv(u.lamp, false, this.lamp || view)
    gl.uniform4f(u.dry, ...this.dry, this.dryNow); gl.uniform4f(u.hit, H ? H.x : 0, H ? H.y : 0, H ? H.r : 1, H && !this.still ? since : -1); gl.uniform3fv(u.dryAt, ball(this.dry[0], this.dry[1])); gl.uniform3fv(u.hitAt, H ? H.dir : [0, 1, 0]); gl.uniform1f(u.lagoon, this.lagoon); const me = this.alive.get(this.me); gl.uniform4f(u.me, ...(me ? [...me.dir, me.r * 1.5] : [0, 1, 0, 0]))
    gl.bindVertexArray(this.landV); gl.drawElements(gl.TRIANGLES, this.landN, gl.UNSIGNED_SHORT, 0)
    if (this.split > .002) { this.common(this.cutP, view, eye, sun, t); gl.bindVertexArray(this.cutV); gl.drawArrays(gl.TRIANGLES, 0, this.cutN) }
    this.bodies(view, eye, sun, t, counts)
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false)
    if (this.zoom < .8) { this.common(this.cloud, view, eye, sun, t); this.bind([this.cloud.u.clouds, this.clouds]); gl.enable(gl.CULL_FACE); gl.frontFace(gl.CW); gl.cullFace(gl.FRONT); gl.bindVertexArray(this.cloudV); gl.drawElements(gl.TRIANGLES, this.landN, gl.UNSIGNED_SHORT, 0); gl.disable(gl.CULL_FACE); gl.frontFace(gl.CCW) }
    const arcs = []                                                   // вблизи одна дуга: у того, на кого смотрим
    for (const [key, l] of this.links) { const live = real < l.until && !l.a.end && !l.b.end; l.on += ((live ? 1 : 0) - l.on) * .12; if (!live && l.on < .02) { this.links.delete(key); continue } if (dot(l.a.dir, eye) > R * .8 && (this.zoom < .5 || l.a.uid === this.follow)) arcs.length < 320 && arcs.push(...l.a.pos, ...l.b.pos, l.on * (this.chosen && l.a.sp.id !== this.chosen ? .15 : 1), l.seed) }
    if (arcs.length) { this.common(this.arc, view, eye, sun, t); gl.bindBuffer(gl.ARRAY_BUFFER, this.arcB); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(arcs), gl.DYNAMIC_DRAW); gl.bindVertexArray(this.arcV); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 58, arcs.length / 8) }
    if (this.sparkDirty) { gl.bindBuffer(gl.ARRAY_BUFFER, this.dustB); gl.bufferData(gl.ARRAY_BUFFER, this.sparks, gl.DYNAMIC_DRAW); this.sparkDirty = false }
    this.common(this.dust, view, eye, sun, this.still ? t : real); gl.uniform1f(this.dust.u.px, px * 2); gl.bindVertexArray(this.dustV); gl.drawArrays(gl.POINTS, 0, SPARKS)
    gl.depthMask(true); gl.disable(gl.BLEND); gl.disable(gl.DEPTH_TEST)
    if (this.multiF) { gl.bindFramebuffer(gl.READ_FRAMEBUFFER, this.multiF); gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, this.flatF); gl.blitFramebuffer(0, 0, w, h, 0, 0, w, h, gl.COLOR_BUFFER_BIT, gl.NEAREST) }
    gl.bindVertexArray(this.fullV); let src = this.shot, sw = w, sh = h
    gl.useProgram(this.down.prog); this.glow.forEach((g, i) => { gl.bindFramebuffer(gl.FRAMEBUFFER, g.f); gl.viewport(0, 0, g.w, g.h); this.bind([this.down.u.src, src]); gl.uniform2f(this.down.u.px, 1 / sw, 1 / sh); gl.uniform1f(this.down.u.first, i ? 0 : 1); gl.drawArrays(gl.TRIANGLES, 0, 3); src = g.t; sw = g.w; sh = g.h })
    gl.useProgram(this.up.prog); gl.enable(gl.BLEND); for (let i = this.glow.length - 1; i > 0; i--) { const a = this.glow[i], b = this.glow[i - 1]; gl.bindFramebuffer(gl.FRAMEBUFFER, b.f); gl.viewport(0, 0, b.w, b.h); this.bind([this.up.u.src, a.t]); gl.uniform2f(this.up.u.px, 1 / a.w, 1 / a.h); gl.drawArrays(gl.TRIANGLES, 0, 3) } gl.disable(gl.BLEND)
    const l = this.look.u; gl.useProgram(this.look.prog); gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, w, h); this.bind([l.src, this.shot], [l.glow, this.glow[0].t]); gl.uniform1f(l.crisp, this.quality < 1 ? .22 : .12); gl.uniform1f(l.now, t % 10); gl.uniform2f(l.px, 1 / w, 1 / h); gl.uniform1f(l.flash, since > 0 && since < 1 && !this.still && dot(H.dir, norm(eye)) > .2 ? .3 * Math.exp(-since * 7) : 0)
    gl.drawArrays(gl.TRIANGLES, 0, 3); this.onframe?.(this)
  }
  // --- портрет: одно существо на прозрачном фоне ---
  sit(sp) { this.model = sp ? {pos: [0, R, 0], dir: [0, 1, 0], yaw: .4, r: 6, gear: sp.gear, row: this.row(sp), seed: .37, t: this.model ? this.now() - .35 : 0, end: 0, sp, size: anatomy(sp)} : null }
  pose1(box) {
    const gl = this.gl, k = Math.min(2, devicePixelRatio || 1), w = Math.round(box.width * k), h = Math.round(box.height * k), c = this.model, t = this.still ? 30 : this.now(); if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h }
    gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.viewport(0, 0, w, h); gl.clearColor(0, 0, 0, 0); gl.enable(gl.DEPTH_TEST); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); if (!c) return
    let {top, wide} = c.size
    if (gearOf(c)) { wide = Math.max(wide, c.size.beast ? wide + .15 : 1.75); if (gearOf(c) >> 10 & 15) top += c.size.beast ? .75 : 1.1 }
    if (!this.still) c.yaw += .012
    const size = Math.max(top * .56, wide * h / w) * c.r * 1.12, mid = [0, R + top * c.r * .47, 0], dist = size / Math.tan(FOV / 2) + 6, eye = add(mid, norm([0, .28, 1]), dist), fwd = norm(add(mid, eye, -1)), right = [1, 0, 0], up = cross(right, fwd)
    this.view = this.matrix({eye, fwd, right, up}, w, h); this.lamp = null; this.put(this.data, 0, c); gl.bindBuffer(gl.ARRAY_BUFFER, this.inst[0]); gl.bufferData(gl.ARRAY_BUFFER, this.data.subarray(0, WIDE), gl.DYNAMIC_DRAW); this.bodies(this.view, eye, norm([-.55, .62, .5]), t, [1, 0])
  }
}

function invert(m) {
  const a = [...m], r = Array.from({length: 16}, (_, i) => i % 5 ? 0 : 1)
  for (let c = 0; c < 4; c++) {
    let p = c; for (let i = c + 1; i < 4; i++) if (Math.abs(a[c * 4 + i]) > Math.abs(a[c * 4 + p])) p = i
    for (let k = 0; k < 4; k++) { for (const q of [a, r]) { const x = q[k * 4 + c]; q[k * 4 + c] = q[k * 4 + p]; q[k * 4 + p] = x } }
    const d = a[c * 4 + c]; for (let k = 0; k < 4; k++) { a[k * 4 + c] /= d; r[k * 4 + c] /= d }
    for (let i = 0; i < 4; i++) if (i !== c) { const f = a[c * 4 + i]; for (let k = 0; k < 4; k++) { a[k * 4 + i] -= f * a[k * 4 + c]; r[k * 4 + i] -= f * r[k * 4 + c] } }
  }
  return new Float32Array(r)
}

// Мышь, палец и клавиши. click(существо, точка квадрата), touch() зовётся, когда человек взялся за камеру сам.
export function controls(P, {wheel = true, click = () => {}, hover = () => {}, touch = () => {}} = {}) {
  const c = P.canvas, fingers = new Map(); let far = 0, gap = 0, angle = 0, last = 0
  const grip = () => { P.trip = null; P.zoomTo = P.zoom; touch() }, two = () => { const [a, b] = [...fingers.values()]; return [Math.hypot(a[0] - b[0], a[1] - b[1]), Math.atan2(b[1] - a[1], b[0] - a[0])] }
  c.addEventListener('pointerdown', ev => { fingers.set(ev.pointerId, [ev.clientX, ev.clientY]); c.setPointerCapture(ev.pointerId); if (fingers.size === 1) far = 0; else [gap, angle] = two(); P.spin = [0, 0]; hover(null, ev) })
  c.addEventListener('pointermove', ev => {
    const p = fingers.get(ev.pointerId); if (!p) { if (ev.pointerType === 'mouse') hover(P.pick(ev), ev); return }
    const dx = ev.clientX - p[0], dy = ev.clientY - p[1], was = far; far += Math.abs(dx) + Math.abs(dy); p[0] = ev.clientX; p[1] = ev.clientY; if (far < 6) return
    if (was < 6) grip()
    if (fingers.size > 1) { const [g, a] = two(); if (gap) P.zoomTo = clamp(P.zoomTo + Math.log(g / gap) / 2.97, 0, 1); let d = a - angle; if (Math.abs(d) < 1) P.twist(d); gap = g; angle = a; return }
    if (ev.buttons & 2) return P.twist(-dx * .006)
    P.follow = null; const k = 2 * Math.tan(FOV / 2) * (P.cam.dist - (P.zoom < .4 ? R * (1 - P.zoom) : 0)) / c.clientHeight / R, now = performance.now(), dt = Math.max(8, now - last) / 1000; last = now
    P.move(-dx * k, -dy * k); P.spin = [-dx * k / dt * .6, -dy * k / dt * .6].map(v => clamp(v, -2, 2))
  })
  const up = ev => { if (!fingers.delete(ev.pointerId)) return; if (performance.now() - last > 80) P.spin = [0, 0]; if (ev.type === 'pointerup' && far < 6 && !fingers.size) click(P.pick(ev), P.spot(ev)) }
  c.addEventListener('pointerup', up); c.addEventListener('pointercancel', up); c.addEventListener('pointerleave', ev => hover(null, ev)); c.addEventListener('contextmenu', ev => ev.preventDefault())
  if (wheel) c.addEventListener('wheel', ev => { ev.preventDefault(); const f = P.follow, z = P.trip ? P.zoom : P.zoomTo; grip(); P.follow = f; P.zoomTo = clamp(z - ev.deltaY * (ev.deltaMode ? .03 : .0009), 0, 1) }, {passive: false})
  c.tabIndex = 0
  c.addEventListener('keydown', ev => { const s = .12 * (1.15 - P.zoom), k = {ArrowLeft: [-s, 0], ArrowRight: [s, 0], ArrowUp: [0, -s], ArrowDown: [0, s]}[ev.key], z = {'+': .1, '=': .1, '-': -.1}[ev.key]; if (!k && !z) return; ev.preventDefault(); if (k) { grip(); P.follow = null; P.move(...k) } else { const f = P.follow; grip(); P.follow = f; P.zoomTo = clamp(P.zoom + z, 0, 1) } })
}
