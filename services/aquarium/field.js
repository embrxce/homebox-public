// Адреса на поле, цвета видов и река родов. Общие для страницы на homebox и для сайта: без зависимостей, без внешних запросов.
export const SIDE = 512, N = SIDE * SIDE

// Память одномерная, поле двумерное. Кривая Гильберта сохраняет соседство: рядом в памяти, значит рядом на поле.
export const place = new Uint32Array(N)
for (let d = 0; d < N; d++) {
  let x = 0, y = 0, t = d
  for (let s = 1; s < SIDE; s *= 2) {
    const rx = 1 & (t >> 1), ry = 1 & (t ^ rx)
    if (!ry) { if (rx) { x = s - 1 - x; y = s - 1 - y } const q = x; x = y; y = q }
    x += s * rx; y += s * ry; t >>= 2
  }
  place[d] = y * SIDE + x
}

// Природные тона: сланец, мох, кость, кора, глубина, лишайник. Род выбирает тон, вид светлее или темнее. Красный только у паразитов.
const TONES = [[74, 112, 120], [104, 120, 74], [178, 164, 136], [122, 90, 70], [62, 78, 112], [140, 160, 148]], PEST = [201, 58, 40]
export function pigment(sp) {
  if (sp.role === 'parasite') return PEST
  const g = Math.imul((sp.genus ?? sp.id) | 0, 2654435761) >>> 0, h = ((sp.hue % 1) + 1) % 1, k = .72 + .5 * Math.abs(h * 2 - 1)
  return TONES[(g >>> 9) % TONES.length].map(v => Math.min(225, Math.round(v * k)))
}
export const css = sp => `rgb(${pigment(sp)})`

// ---------- река родов ----------
// Ширина полосы это доля рода. Паразиты лежат на дне, над ними роды по старшинству. Пустой верх это роды, которых поодиночке не разглядеть.
export function river(canvas, points, book, {marks = []} = {}) {
  const box = canvas.getBoundingClientRect(), k = Math.min(2, devicePixelRatio || 1), W = Math.round(box.width * k), H = Math.round(box.height * k), g = canvas.getContext('2d'), len = points.length
  canvas.width = W; canvas.height = H
  if (len < 2 || !W) return () => null
  const t0 = points[0][0], t1 = points[len - 1][0], X = i => (points[i][0] - t0) / (t1 - t0) * W, ids = [...new Set(points.flatMap(p => Object.keys(p[3])))].map(Number).sort((a, b) => (a > 0) - (b > 0) || Math.abs(a) - Math.abs(b))
  const bands = [], floor = new Float32Array(len)
  for (const id of ids) {
    if (!book[id]) continue
    const raw = points.map(p => (p[3][id] || 0) / p[1]), low = Float32Array.from(floor)
    for (let i = 0; i < len; i++) floor[i] += (raw[Math.max(0, i - 1)] + 2 * raw[i] + raw[Math.min(len - 1, i + 1)]) / 4
    const high = Float32Array.from(floor), y = v => H - v * H, edge = (a, i, back) => { const j = back ? i + 1 : i - 1, m = (X(i) + X(j)) / 2; g.bezierCurveTo(m, y(a[j]), m, y(a[i]), X(i), y(a[i])) }
    bands.push([id, low, high]); g.fillStyle = css({...book[id], id: Math.abs(id)})
    for (let i = 0; i < len; i++) {
      if (high[i] <= low[i]) continue
      let j = i; while (j + 1 < len && high[j + 1] > low[j + 1]) j++
      const a = Math.max(0, i - 1), b = Math.min(len - 1, j + 1)
      g.beginPath(); g.moveTo(X(a), y(low[a])); if (high[a] > low[a]) g.lineTo(X(a), y(high[a]))
      for (let q = a + 1; q <= b; q++) edge(high, q)
      g.lineTo(X(b), y(low[b])); for (let q = b - 1; q >= a; q--) edge(low, q, true)
      g.fill(); i = b
    }
  }
  for (const m of marks) if (m.t > t0 && m.t < t1) { g.fillStyle = m.color; g.fillRect((m.t - t0) / (t1 - t0) * W - k / 2, 0, k, H) }
  return ev => {
    const b = canvas.getBoundingClientRect(), t = t0 + (ev.clientX - b.left) / b.width * (t1 - t0), v = 1 - (ev.clientY - b.top) / b.height
    let i = points.findIndex(p => p[0] >= t); if (i < 0) i = len - 1
    if (i && t - points[i - 1][0] < points[i][0] - t) i--
    for (const [id, low, high] of bands) if (v >= low[i] && v < high[i]) return {id, t: points[i][0], share: high[i] - low[i], sp: book[id]}
    return {id: null, t: points[i][0]}
  }
}
