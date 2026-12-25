// Шейдеры планеты. Тяжёлое (горы, кожа, туманность) считается один раз при открытии в текстуры, в каждом кадре только читается.
// В Windows браузер переводит их для компилятора Direct3D, а он разворачивает каждый вызов функции на месте: одна большая программа собиралась 30 секунд
// или роняла видеодрайвер страницы. Поэтому программ много и они мелкие, высота и наклон считаются в два прохода, а кривая хребта приходит готовой.
export const RADIUS = Math.sqrt(512 * 512 / 4 / Math.PI), GENES = 20
const HEAD = `#version 300 es
precision highp float; precision highp int; precision highp usampler2D; precision highp sampler2DArray; precision highp samplerCube; precision highp sampler2DShadow;
`
const COMMON = HEAD + `
uniform mat4 cam; uniform vec3 eye, sun; uniform float now, winter, rise, reach, split, ice, flood, gamma;   // rise: 0 издалека, 1 на земле; split: насколько разошлись доли; ice: сколько планеты подо льдом; flood: уровень воды
const float R = ${RADIUS.toFixed(4)};
vec3 rift(vec3 d) { return normalize(vec3(d.x < 0. ? -1. : 1., 0., d.z < 0. ? -1. : 1.)) * split; }
`
// Целочисленный шум: тот же самый считает planet.js, поэтому существа стоят ровно на горах.
const NOISE = `
int hash3(ivec3 p) { int h = p.x * 374761393 + p.y * 668265263 + p.z * 1103515245; h = (h ^ int(uint(h) >> 13u)) * 1274126177; return h ^ int(uint(h) >> 16u); }
float edge3(int h, vec3 d) { int k = h & 15; float u = k < 8 ? d.x : d.y, v = k < 4 ? d.y : (k == 12 || k == 14 ? d.x : d.z); return ((k & 1) == 0 ? u : -u) + ((k & 2) == 0 ? v : -v); }
float pn(vec3 p) { vec3 fl = floor(p), f = p - fl, w = f * f * f * (f * (f * 6. - 15.) + 10.); ivec3 i = ivec3(fl);
  #define G(a, b, c) edge3(hash3(i + ivec3(a, b, c)), f - vec3(a, b, c))
  return mix(mix(mix(G(0,0,0), G(1,0,0), w.x), mix(G(0,1,0), G(1,1,0), w.x), w.y), mix(mix(G(0,0,1), G(1,0,1), w.x), mix(G(0,1,1), G(1,1,1), w.x), w.y), w.z); }
float fbm(vec3 p) { float s = 0., a = .5; for (int i = 0; i < 6; i++) { s += a * pn(p); p = p * 2.03 + 7.1; a *= .5; } return s; }`
export const FULL_V = `#version 300 es
in vec3 a; out vec2 uv; void main() { uv = a.xy * .5 + .5; gl_Position = vec4(a.xy, 1., 1.); }`

// ---------- один раз при открытии ----------
const FACE = `
uniform int face; in vec2 uv; layout(location = 0) out vec4 c0; layout(location = 1) out vec4 c1;
vec3 way(vec2 q) { q = q * 2. - 1.; return normalize(face == 0 ? vec3(1., -q.y, -q.x) : face == 1 ? vec3(-1., -q.y, q.x) : face == 2 ? vec3(q.x, 1., q.y) : face == 3 ? vec3(q.x, -1., -q.y) : face == 4 ? vec3(q.x, -q.y, 1.) : vec3(-q.x, -q.y, -1.)); }`
const PACK = `
vec2 pack(float x) { float v = clamp(x, 0., 1.) * 65535.; float hi = floor(v / 256.); return vec2(hi, floor(v - hi * 256.)) / 255.; }
float unpack(vec2 v) { v = floor(v * 255. + .5); return (v.x * 256. + v.y) / 65535.; }`
// Поверхность, первый проход: высота рельефа, высота над морем, горы. Поле на одну точку шире грани, чтобы у края было с чем сравнить.
export const LAND_H = HEAD + NOISE + FACE + PACK + `
uniform float size;
vec3 warp(vec3 p) { return p * 1.35 + vec3(pn(p * 1.7 + 11.), pn(p * 1.7 + 23.), pn(p * 1.7 + 37.)) * .45; }
vec3 lay(vec3 p) {                                                   // суша или море, горы, высота вместе с мелочью
  vec3 q = warp(p); float h = pn(q) + .5 * pn(q * 2.03 + 5.) + .25 * pn(q * 4.1 + 9.) + .12 * pn(q * 8.3 + 3.) + .02;
  float a = 1. - abs(pn(q * 3.1 + 17.)), b = 1. - abs(pn(q * 6.3 + 29.)), m = a * a * a * (.55 + .45 * b * b) * smoothstep(.02, .40, h);
  float d = .06 * pn(q * 17.) + .034 * pn(q * 35.) + .018 * pn(q * 71.) + .010 * pn(q * 140.); h += d;
  float c = 1. - abs(pn(q * 13. + 3.)), e = 1. - abs(pn(q * 27. + 8.)), f = 1. - abs(pn(q * 55. + 1.));
  float up = max(h, h * .35) * 4. + m * (8. + 3.4 * c * c + 1.5 * e * e + .7 * f * f) + max(0., h) * (.9 * c * c + .5 * e);
  return vec3(h, m, up); }
void main() { vec3 k = lay(way((gl_FragCoord.xy - 1.) / size)); c0 = vec4(pack((k.z + 8.) / 32.), pack(k.x * .25 + .5)); c1 = vec4(k.y, 0., 0., 1.); }`
// Второй проход. c0: цвет и высота над морем, c1: нормаль и затенение впадин.
export const BAKE_LAND = HEAD + NOISE + FACE + PACK + `
uniform float size; uniform sampler2D high, hills;
vec3 at(ivec2 q) { return way((vec2(q) + .5) / size) * (${RADIUS.toFixed(2)} + (unpack(texelFetch(high, q + 1, 0).rg) * 32. - 8.) * .62); }
void main() {
  ivec2 q = ivec2(gl_FragCoord.xy); vec3 p = way(uv), n = normalize(cross(at(q + ivec2(1, 0)) - at(q - ivec2(1, 0)), at(q + ivec2(0, 1)) - at(q - ivec2(0, 1)))); if (dot(n, p) < 0.) n = -n;
  float steep = 1. - dot(n, p), h = (unpack(texelFetch(high, q + 1, 0).ba) - .5) * 4., m = texelFetch(hills, q + 1, 0).r;
  float lat = abs(p.y), damp = fbm(p * 2.6 + 41.) + .10, spot = fbm(p * 9. + 5.), fine = fbm(p * 38. + 2.), warm = 1. - smoothstep(.15, .85, lat + spot * .3);
  vec3 grass = mix(vec3(.060, .110, .078), vec3(.120, .150, .070), smoothstep(-.2, .3, spot)), dry = mix(vec3(.31, .205, .115), vec3(.42, .31, .19), smoothstep(-.2, .25, spot + fine)), forest = vec3(.024, .062, .052);
  vec3 c = mix(dry, grass, smoothstep(-.10, .10, damp + fine * .3)); c = mix(c, forest, smoothstep(.12, .24, damp + fine * .5) * (1. - m)); c = mix(c, vec3(.17, .19, .175), (1. - warm) * .6);
  c = mix(c, vec3(.50, .41, .28), 1. - smoothstep(.006, .040, h + fine * .03));                                   // пляж
  vec3 rock = mix(vec3(.150, .125, .112), vec3(.27, .225, .19), smoothstep(-.3, .3, fine + spot * .5)); c = mix(c, rock, clamp(smoothstep(.05, .20, steep) + smoothstep(.30, .50, m), 0., 1.));
  c = mix(c, vec3(.78, .83, .86), smoothstep(.66, .76, m + fine * .22 + (1. - warm) * .16) * (1. - smoothstep(.22, .42, steep)));   // снег на вершинах
  c = mix(c, vec3(.80, .85, .88), smoothstep(.86, .90, lat + fine * .07) * step(0., h));
  vec3 bed = mix(vec3(.30, .27, .19), vec3(.035, .065, .075), smoothstep(0., -.22, h)) * (.8 + .5 * fine); c = mix(c, bed, 1. - smoothstep(-.004, .004, h)); c *= .88 + .5 * fine;
  c0 = vec4(sqrt(clamp(c, 0., 1.)), clamp(.5 + h * 1.4, 0., 1.)); c1 = vec4(n * .5 + .5, clamp(1. - steep * 1.3 + fine * .25, 0., 1.));
}`
// Космос: туманность из двух тонов и рукав галактики. Звёзды рисуются отдельно точками, поэтому они острые. c1: облака планеты.
export const BAKE_SKY = HEAD + NOISE + FACE + `
void main() {
  vec3 p = way(uv), w = vec3(fbm(p * 1.4 + 3.), fbm(p * 1.4 + 13.), fbm(p * 1.4 + 31.)), q = p + w * .9, axis = normalize(vec3(.35, .82, .30));
  float band = dot(p, axis) + w.x * .35, arm = exp(-band * band * 7.), a = fbm(q * 2.1), b = fbm(q * 4.3 + 20.), thin = 1. - abs(fbm(q * 3.2 + 50.)) * 3.2, dust = smoothstep(-.05, .34, fbm(q * 3.6 + 70.) + .12 * b);
  vec3 c = vec3(.0022, .0036, .0068) + vec3(.012, .036, .070) * arm * (.6 + 2.2 * max(0., a)) ;
  c += vec3(.030, .170, .215) * pow(max(0., thin), 3.) * arm * 1.3 * smoothstep(-.25, .3, b);
  c += vec3(.42, .15, .055) * pow(max(0., a + .30), 2.2) * exp(-pow(band - .06, 2.) * 11.) * 1.7;                       // тёплая сердцевина
  c += vec3(.42, .24, .13) * pow(max(0., thin * .8 + b * .7), 5.) * exp(-band * band * 26.) * .7;
  c *= 1. - dust * arm * .82; float mist = pow(max(0., fbm(p * 40. + 5.) + .5), 5.) * arm; c += vec3(.10, .12, .14) * mist * .35 * (1. - dust);
  c0 = vec4(sqrt(clamp(c, 0., 1.)), 1.);
  vec3 z = p * vec3(1.6, 3.4, 1.6), v = vec3(fbm(z + 5.), fbm(z + 17.), fbm(z + 29.)); float k = fbm(z * 1.3 + v * 1.9) + .30 * fbm(z * 5. + v * 3.) + .10 * fbm(p * 34.);
  c1 = vec4(smoothstep(.17, .46, k), smoothstep(.0, .5, k), 0., 1.);
}`
// Кожа и грунт: плитка с нормалями (rg), высотой (b) и пятнами (a). Слои: чешуя, бородавки, складки, хитин, шерсть, камень, песок, мох, вода, лёд.
const SKIN = [
  'vec3 c = cell(u * vec2(12.), 12., .22); float e = smoothstep(.0, .16, c.y - c.x); return vec2(e * (.55 + .45 * sqrt(max(0., 1. - c.x * c.x * 1.6))) + .05 * fb(u * 32., 32.), c.z);',
  'vec3 c = cell(u * 7., 7., .95), d = cell(u * 19., 19., .9); float r = .24 + .22 * c.z, k = sqrt(max(0., 1. - c.x * c.x / r / r)), s = sqrt(max(0., 1. - d.x * d.x * 9.)); return vec2(.62 * k + .22 * s + .10 * fb(u * 40., 40.), k);',
  'float w = fb(u * 5., 5.), a = 1. - abs(fb(u * vec2(5., 11.) + w * 1.2, 55.)) * 2.2, b = 1. - abs(fb(u * vec2(22., 13.), 286.)) * 2.4; vec3 c = cell(u * 26., 26., .9); return vec2(.55 * (1. - pow(max(0., a), 4.)) + .3 * (1. - pow(max(0., b), 5.)) + .12 * smoothstep(0., .3, c.y - c.x), smoothstep(.72, .96, a));',
  'float r = abs(fract(u.y * 6.) - .5) * 2., plate = smoothstep(0., .14, 1. - r) * (.72 + .28 * r); vec3 c = cell(u * 23., 23., .9); return vec2(plate - .20 * smoothstep(.20, .05, c.x) + .05 * fb(u * vec2(50., 10.), 50.), r);',
  'float w = fb(u * 4., 4.) * .8; return vec2(.5 + .55 * fb(vec2(u.x * 60. + w * 3., u.y * 7.), 420.) + .4 * fb(vec2(u.x * 120., u.y * 12. + w), 120.), .5 + w);',
  'vec3 c = cell(u * 5. + fb(u * 6., 6.) * .35, 5., .95), d = cell(u * 13. + fb(u * 9., 9.) * .3, 13., .95); return vec2(.5 * smoothstep(0., .22, c.y - c.x) + .25 * smoothstep(0., .2, d.y - d.x) + .32 * fb(u * 10., 10.) + .10 * c.z, c.z);',
  'float w = fb(u * 3., 3.); vec3 c = cell(u * 44., 44., .9); return vec2(.42 + .30 * sin(6.2832 * (u.y * 11. + w * 1.5)) * smoothstep(-.4, .3, fb(u * 2. + 9., 2.)) + .16 * fb(u * 34., 34.) + .28 * sqrt(max(0., 1. - c.x * c.x * 12.)) * step(.72, c.z), step(.72, c.z) * smoothstep(.3, .2, c.x));',
  'vec3 c = cell(u * 30., 30., .95), d = cell(u * 11., 11., .95); return vec2(.45 * (1. - c.x) * (.6 + .4 * c.z) + .45 * sqrt(max(0., 1. - d.x * d.x)) + .22 * fb(u * vec2(60.), 60.), c.z);',
  'float a = fb(u * 4., 4.), b = fb(u * 9. + a, 9.); return vec2(.5 + .4 * a + .35 * (1. - abs(b) * 2.), 0.);',
  'vec3 c = cell(u * 4. + fb(u * 5., 5.) * .25, 4., .95), d = cell(u * 11. + fb(u * 7., 7.) * .2, 11., .95); return vec2(.7 * smoothstep(0., .05, c.y - c.x) + .22 * smoothstep(0., .04, d.y - d.x) + .06 * fb(u * 20., 20.), 1. - smoothstep(0., .06, c.y - c.x));']
// Первый проход для слоя k: высота (rg) и пятна (b). Второй собирает из высоты наклон.
export const SKIN_H = SKIN.map((body, k) => HEAD + PACK + `
in vec2 uv; const float layer = ${k}.; out vec4 color;
vec2 h2(vec2 p, float per) { p = mod(p, per); vec3 q = fract(vec3(p.xyx) * vec3(.1031, .1030, .0973) + layer * .017); q += dot(q, q.yzx + 33.33); return fract((q.xx + q.yz) * q.zy); }
float vn(vec2 p, float per) { vec2 i = floor(p), f = p - i; f = f * f * f * (f * (f * 6. - 15.) + 10.); return mix(mix(h2(i, per).x, h2(i + vec2(1, 0), per).x, f.x), mix(h2(i + vec2(0, 1), per).x, h2(i + vec2(1, 1), per).x, f.x), f.y) * 2. - 1.; }
float fb(vec2 p, float per) { float s = 0., a = .5; for (int i = 0; i < 5; i++) { s += a * vn(p, per); p *= 2.; per *= 2.; a *= .5; } return s; }
vec3 cell(vec2 p, float per, float jit) { vec2 i = floor(p), f = p - i; float a = 9., b = 9., id = 0.; for (int y = -1; y < 2; y++) for (int x = -1; x < 2; x++) { vec2 g = vec2(x, y), r = h2(i + g, per); float d = length(g + .5 + (r - .5) * jit + vec2(mod(i.y + g.y, 2.) * .5 - .25, 0.) * (1. - jit) - f); if (d < a) { b = a; a = d; id = r.x; } else if (d < b) b = d; } return vec3(a, b, id); }
vec2 height(vec2 u) { ${body} }
void main() { vec2 h = height(uv); color = vec4(pack(h.x / 3. + .33), clamp(h.y, 0., 1.), 1.); }`)
export const BAKE_SKIN = HEAD + PACK + `
uniform sampler2D high; out vec4 color; int S;
float hi(int x, int y) { ivec2 q = ivec2(gl_FragCoord.xy) + ivec2(x, y); return (unpack(texelFetch(high, ivec2((q.x + S) % S, (q.y + S) % S), 0).rg) - .33) * 3.; }
void main() { S = textureSize(high, 0).x; float k = 5.5 * .5 * float(S) / 512.; color = vec4(clamp(vec2(hi(-1, 0) - hi(1, 0), hi(0, -1) - hi(0, 1)) * k + .5, 0., 1.), clamp(hi(0, 0), 0., 1.), texelFetch(high, ivec2(gl_FragCoord.xy), 0).b); }`

// ---------- свет и воздух ----------
const LIGHT = `
const vec3 AIR = vec3(.20, .46, .56), DUSK = vec3(.95, .42, .16);
float daylight(vec3 up) { return smoothstep(-.16, .34, dot(up, sun)); }
vec3 horizon(vec3 d) { float s = pow(max(0., dot(d, sun)), 5.); return mix(vec3(.145, .27, .31), vec3(.62, .40, .23), s * .75); }
vec3 airy(vec3 c, vec3 at, vec3 up) {                                // дымка: вблизи прячет только самое дальнее, издалека светлый край
  float d = distance(at, eye); vec3 v = (eye - at) / d; float near = 1. - exp(-max(0., d - 34.) * .0125), rim = pow(1. - max(0., dot(up, v)), 3.5), day = daylight(up);
  c = mix(c, mix(AIR, DUSK * .8, exp(-pow((dot(up, sun) - .02) * 5., 2.)) * .55) * (day * .95 + .025), rim * .62 * (1. - rise)); return mix(c, horizon(-v), near * .82 * rise); }`
// Три программы из одного текста: 0 тело, 1 щупальца, ноги и лишние головы, 2 кольца замка и органы.
export const BODY_V = [0, 1, 2].map(part => COMMON + `
in vec3 a; in vec4 b; in vec3 m; in vec3 pos; in vec4 how; in vec4 life; in vec2 mark; in float gear;   // how: поворот, размер, вид, случайность; life: родился, умер, зародыш, сухость; mark: выделен, мой
uniform highp sampler2D genes, spine; uniform float chosen, flatness; uniform mat4 lamp;
out vec3 at, nor, tan_, up_; out vec4 skin; out vec2 tex; out vec4 shade; out float dark; flat out vec4 who; flat out vec4 state;
vec4 g(int k) { return texelFetch(genes, ivec2(k, int(how.z + .5)), 0); }
vec4 bone(float u, int from) { float x = clamp(u, 0., 1.) * 64.; int i = min(63, int(x)), row = int(how.z + .5); return mix(texelFetch(spine, ivec2(from + i, row), 0), texelFetch(spine, ivec2(from + i + 1, row), 0), x - float(i)); }
vec3 line(float u) { return bone(u, 0).xyz; }                       // хребет: радиус, высота, вперёд; кривую через девять точек посчитал planet.js
float lv(int k) { return float((int(gear + .5) >> (2 * k)) & 3); }    // пасть, панцирь, шипы, замок, лист, парус, стая, сердце
float T_; vec4 s_, w_;                                               // часы тела; лопасти; ходьба: пар ног, длина ноги, покачивание, это зверь
// Точка на теле. Растение растёт вверх, у зверя хребет лежит кривой от хвоста (u = 0) до морды (u = 1).
vec3 shell(float u, float th) {
  vec3 p = line(u), o; float r = p.x * (1. + sqrt(lv(1)) * .16 * (1. - fract(u * 7.)) * smoothstep(.1, .2, u) * smoothstep(1., .85, u)), c = cos(th), s = sin(th);
  if (w_.w < .5) { float w = s_.w > 5.5 ? pow(abs(cos(th * s_.x * .5 + s_.z * u * 6.)), 3.) * 2. - 1. : cos(th * s_.x + s_.z * u * 6.); r *= 1. + s_.y * w * smoothstep(0., .45, u); o = vec3(r * c + p.z, p.y, r * s); }
  else { vec2 n = normalize(bone(u, 65).xy + vec2(0., 1e-5));                  // поперёк хребта
    r *= 1. + s_.y * cos(u * s_.x * 6.2832) * smoothstep(.02, .2, u) * smoothstep(.95, .8, u);
    o = vec3(p.z + n.x * r * c, p.y + n.y * r * c, r * s * (1. + s_.z) + w_.z * (sin(u * 7. - T_ * 2.2) * (1. - u * .75) - .2)); }
  return o; }
vec3 face(float u, float th) { float e = .015; vec3 n = cross(shell(min(1., u + e), th) - shell(max(0., u - e), th), shell(u, th + .06) - shell(u, th - .06)); return length(n) < 1e-7 ? vec3(0., 1., 0.) : normalize(n) * (w_.w < .5 ? 1. : -1.); }
// Куда на теле садится часть номер j: точка и три оси с размером (наружу, вверх, вбок). Нулевой размер прячет ненужную.
// Ветки только выбирают место и направление, само тело (shell, face) считается один раз в конце.
vec3 seat(int j, out mat3 M) {
  float t = T_, bend = sin(t * 1.1 + float(j)) * .06, z = 0., u = .5, th = 0., deep = 1., wink = 1., side; bool beast = w_.w > .5, lean = false, own = false; vec4 ex = g(15);
  vec3 o = vec3(1., 0., 0.), push = vec3(0.), mul = vec3(1.), A = o, B = vec3(0., 1., 0.), C = vec3(0., 0., 1.);
  if (j < 12) { float L = max(lv(2), ex.z); z = float(j) + .5 > L * 4. ? 0. : .42 + .13 * L;
    if (beast) { u = .20 + .62 * (float(j) + .5) / max(1., L * 4.); lean = true; push = vec3(-.35, 0., (mod(float(j), 2.) - .5) * .5); z *= .55 + .75 * sin(3.1416 * (u - .1) / .8); }
    else { th = float(j) * 2.4 + .6; u = .22 + .58 * fract(float(j) * .618); o = normalize(vec3(cos(th), .3, sin(th))); } }
  else if (j < 16) { float L = lv(0), k = float(j - 12), n = k < 1.5 ? 1. : .62, open; side = mod(k, 2.) * 2. - 1.; z = k + .5 > (L > 2.5 ? 4. : L > .5 ? 2. : 0.) ? 0. : (.46 + .16 * L) * n; open = side * (.18 + .16 * sin(t * 2.3)); own = true;
    if (beast) { u = .955; th = side * (k < 1.5 ? 1.89 : 2.55); deep = k < 1.5 ? .79 : .72; vec3 e = line(1.) - line(.93); A = normalize(normalize(vec3(e.z, e.y, 0.)) + vec3(0., 0., open)); B = cross(C, A); C *= side; }
    else { u = k < 1.5 ? .62 : .34; th = side * .5; mul = vec3(.9, 1., .9); A = vec3(cos(open), 0., sin(open)); C = vec3(-A.z, 0., A.x) * side; } }
  else if (j < 22) { float k = float(j - 16); z = k + .5 > lv(4) * 2. ? 0. : beast ? .95 : 1.3; side = mod(k, 2.) * 2. - 1.;
    if (beast) { u = .34 + .15 * floor(k / 2.); th = side * .5; o = normalize(vec3(-.4, .8 + bend, side)); } else { th = k * 2.4 + 1.9; u = .16; mul = vec3(.85); o = normalize(vec3(cos(th), bend * 2., sin(th))); } }
  else if (j < 24) { float L = lv(5); side = float(j - 22) * 2. - 1.; z = L < .5 || !beast && j > 22 ? 0. : .85 + .28 * L; own = true;                 // у зверя два крыла, у растения один парус
    if (beast) { float flap = .35 + .32 * sin(t * 1.8); u = .60; th = side * .35; A = vec3(-1., 0., 0.); B = normalize(vec3(-.25, sin(flap), side * cos(flap))); C = cross(A, B); B *= 1.25; }
    else { float sway = bend * 1.6; u = .62; th = 3.1416; mul = vec3(.72, .95, 1.); A = vec3(-1., 0., sway); B = normalize(vec3(-.15, 1., sway)); C = vec3(-sway, 0., -1.); } }
  else if (j < 31) { float k = float(j - 27); z = k + .5 > (lv(6) > .5 ? lv(6) + 1. : 0.) ? 0. : beast ? .62 : 1.; side = mod(k, 2.) * 2. - 1.;
    if (beast) { u = .90 - .05 * floor(k / 2.); th = side * .45; o = normalize(vec3(.55, .5 + bend * 2., side * .55)); own = true; A = vec3(o.x, 0., o.z); B = vec3(o.x * .4, 1., o.z * .4); C = vec3(-o.z, 0., o.x); }
    else { th = k * 1.571 + .8; u = .6; mul = vec3(.85, 1., .85); o = normalize(vec3(cos(th), bend * 3., sin(th))); } }
  else { float k = float(j - 31), row = floor(k / 2.); side = ex.x < 1.5 ? 0. : mod(k, 2.) * 2. - 1.; z = k + .5 > max(ex.x, lv(0) > .5 || mark.y > .5 ? 2. : 0.) ? 0. : (beast ? max(.15, line(.89).x * .62) : .32) * (1. - row * .24) * (ex.x < 1.5 ? 1.7 : 1.);
    wink = mix(1., .12, step(.985, sin(t * .7 + how.w * 40. + row)));
    if (beast) { u = .90 - row * .055; th = side * (.95 - row * .2); lean = true; push = vec3(.75, 0., 0.); } else { th = side * (.42 + row * .38); u = .72 - row * .07; o = normalize(vec3(cos(th), .25, sin(th))); } }
  if (lean) o = normalize(face(u, th) + push);
  if (!own) { vec3 S = normalize(cross(o, abs(o.y) > .95 ? vec3(1., 0., 0.) : vec3(0., 1., 0.))); A = o; B = cross(S, o) * wink; C = S; }
  M = mat3(A * z, B * z, C * z); vec3 at_ = shell(u, th) * mul;
  if (deep < 1.) { vec3 c = line(u); at_ = mix(vec3(c.z, c.y, at_.z - c.x * sin(th) * (1. + s_.z)), at_, deep); }                                            // челюсти сидят глубже кожи
  return at_ - A * (j > 30 ? z * .10 : j < 12 && !beast ? .06 : 0.); }
// Щупальце, нога или лишняя шея номер i: середина в точке q и толщина.
vec3 limb(float i, float q, out float thick, out float kind) {
  vec4 arms = g(10); float t = T_; vec3 o = vec3(0.); thick = 0.; kind = 0.;
  if (w_.w > .5) {
    float pairs = w_.x, L = w_.y, heads = max(0., g(14).w - 1.), n = g(14).y, side = mod(i, 2.) * 2. - 1., k = floor(i / 2.), leg = pairs * 2.;
    if (i < leg - .5) { float u = pairs < 1.5 ? .50 : mix(.36, .70, k / max(1., pairs - 1.)), beat = t * 2. + k * 2.1 + (side > 0. ? 3.1416 : 0.); vec3 c = line(u), hip = vec3(c.z, c.y - c.x * .15, side * c.x * (1. + s_.z) * .80); kind = 1.;
      vec3 foot = vec3(hip.x + (k - (pairs - 1.) * .5) * .22 * L + cos(beat) * .10, max(0., sin(beat)) * .10, hip.z + side * arms.y);
      vec3 knee = mix(hip, foot, .45) + vec3(.10 * (k < .5 ? -1. : 1.), arms.w, side * arms.y * .42), bent = mix(mix(hip, knee, q), mix(knee, foot, q), q); o = mix(bent, q < .5 ? mix(hip, knee, q * 2.) : mix(knee, foot, q * 2. - 1.), .45 * smoothstep(0., .18, abs(q - .5)));
      thick = arms.z * (1.05 - .72 * smoothstep(0., .9, q) + .32 * smoothstep(.86, .97, q)); }
    else if (i < leg + heads - .5) { k = floor((i - leg) / 2.) + 1.; vec3 c = line(.70), h = line(.93); kind = 2.; vec3 tip = vec3(h.z - .22 * k, h.y + .10 * k + .06 * sin(t * 1.3 + i), side * (.62 * k + .1 * sin(t + i * 2.)));   // лишние головы
      vec3 mid_ = vec3(mix(c.z, tip.x, .4), max(c.y, tip.y) + .1, tip.z * .7); o = mix(mix(vec3(c.z, c.y, 0.), mid_, q), mix(mid_, tip, q), q); thick = q > .985 ? 0. : mix(c.x * .62, h.x * .55, smoothstep(0., .6, q)) + h.x * .52 * exp(-(q - .90) * (q - .90) * 82.6); }
    else if (i < leg + heads + n - .5) {                                                                                                                              // усы и грива у головы
      i -= leg + heads; vec3 c = line(.84), s = shell(.84, (i + .5) / n * 6.2832), d = normalize(s - vec3(c.z, c.y, 0.)); float len = arms.y * .8 + .4; thick = .045 * (1. - q * .85); kind = 3.;
      o = s + d * len * q * .8 + vec3(-.35 * q * q * len, -.5 * q * q * len, 0.) + vec3(0., sin(t * 1.7 + i - q * 3.), cos(t * 1.4 + i * 2. - q * 3.)) * .10 * q; }
  } else {
    float on = step(i + .5, arms.x), th = i / max(1., arms.x) * 6.2832 + how.w * 3., reach_ = arms.y * on, sag = g(12).w, lift = g(11).w; vec3 out_ = vec3(cos(th), 0., sin(th)), side = vec3(-out_.z, 0., out_.x);
    float wob = sin(t * 1.3 - q * 4.5 + i * 1.7) * .22 * q, wob2 = cos(t * 1.1 - q * 3.5 + i * 2.3) * .16 * q; thick = (.085 + .05 * step(5.5, s_.w)) * (1. - q * .72 + .5 * exp(-(q - .95) * (q - .95) * 204.) * step(.5, g(14).z)) * on;
    o = out_ * (arms.z + reach_ * (q * .75 + wob2)) + vec3(0., arms.w + reach_ * (lift * q - sag * q * q), 0.) + side * reach_ * wob; }
  return o; }
void main() {
  s_ = g(9); w_ = g(16); vec4 ex = g(13); float t = T_ = now * ex.z + how.w * 60.;
  float grow = clamp((now - life.x) / 1.6, 0., 1.), dying = life.y > 0. ? clamp((now - life.y) / 1.5, 0., 1.) : 0.; grow = 1. - pow(1. - grow, 3.) * cos(grow * 7.);
  float k = how.y * mix(.60, .92, rise) * mix(.12, 1., grow) * (life.z > .5 ? .42 : 1.) * (mark.x > .5 ? 1. : mix(1., smoothstep(.62, .95, distance(pos, eye) / reach), step(.5, rise) * (1. - flatness)));   // между глазом и тем, на кого смотрим, никого
  vec3 p, n, T = vec3(0., 1., 0.); float part = -1., ao = 1., along = 0.; vec2 uv; vec4 sk = g(17);
  ${[`float th = a.z * 6.2831853; p = shell(a.y, th); n = face(a.y, th); T = normalize(shell(min(1., a.y + .02), th) - shell(max(0., a.y - .02), th) + 1e-6); along = a.y;
    float beat = sqrt(lv(7)) * pow(max(0., sin(t * 2.2)), 6.); p += n * (.012 * sin(t * 1.6 - a.y * 5.) + .05 * beat); uv = vec2(a.z * sk.y, a.y * sk.z); skin = vec4(a.y, 0., 0., 0.);`,
  `float i = a.x - 1., th = a.z * 6.2831853, r, r2, kind; vec3 c = limb(i, a.y, r, kind), d = limb(i, min(1., a.y + .03), r2, kind) - limb(i, max(0., a.y - .03), r2, kind); T = normalize(d + vec3(0., 1e-5, 0.));
    float turn_ = i / max(1., g(10).x) * 6.2831853 + how.w * 3.; vec3 ref = w_.w < .5 ? vec3(-sin(turn_), 0., cos(turn_)) : kind > 1.5 && kind < 2.5 ? vec3(-.7, .7, 0.) : vec3(1., 0., 0.), s = normalize(cross(T, ref) + 1e-5), q = cross(s, T); n = s * cos(th) + q * sin(th); p = c + n * r; along = a.y; uv = vec2(a.z * 2., a.y * 5.); part = kind > 1.5 && kind < 2.5 ? -1. : -2.; skin = vec4(kind > 1.5 && kind < 2.5 ? .72 + .26 * a.y : a.y, 0., 0., 0.);`,
  `int j = int(a.x - 20.5);
    if (j > 23 && j < 27) {                                          // кольца замка: их нельзя вылепить заранее, они повторяют тело
      float on = step(float(j) - 23.5, lv(3)), th = a.y * 6.2831853, f = a.z * 6.2831853; vec3 o = normalize(shell(.36 + .16 * float(j - 24), th) - line(.36 + .16 * float(j - 24)).zyx * vec3(1., 1., 0.) + 1e-6), T2 = normalize(line(.42 + .16 * float(j - 24)).zyx * vec3(1., 1., 0.) - line(.36 + .16 * float(j - 24)).zyx * vec3(1., 1., 0.) + 1e-6); n = o * cos(f) + T2 * sin(f);
      p = shell(.36 + .16 * float(j - 24), th) + (o * .05 + n * .075) * on; uv = vec2(a.y * 8., a.z); T = T2;
    } else { mat3 M; p = seat(j, M); p += M * b.xyz; n = normalize(M * m + 1e-6); T = normalize(M[0] + 1e-6); ao = b.w; uv = b.xz * 1.6; }
    part = j < 12 ? 2. : j < 16 ? 0. : j < 22 ? 4. : j < 24 ? 5. : j < 27 ? 3. : j < 31 ? 6. : 7.; skin = vec4(b.xyz, 1.); along = b.x;`][part]}
  float ground_ = p.y + ex.w; p.y += g(14).x * (1. + .12 * sin(t * .9));                       // парящие висят над землёй
  p.y *= mix(1., .45, dying); p.xz *= mix(1., .8, dying);
  vec3 up = normalize(pos), east = normalize(cross(abs(up.y) > .9 ? vec3(1., 0., 0.) : vec3(0., 1., 0.), up)), north = cross(up, east); float co = cos(how.x), si = sin(how.x); vec3 X = east * co + north * si, Z = north * co - east * si;
  vec3 flow = east * sin(now * .5 + dot(pos, east) * .03 + pos.y * .05) + north * cos(now * .41 + pos.x * .045); float h = p.y * p.y * .030 * (1. - winter * .7) * (1. - w_.w);
  at = pos + (X * p.x + up * (p.y - h * .3) + Z * p.z + flow * h * 1.6) * k - up * .35 + rift(pos); nor = normalize(X * n.x + up * n.y + Z * n.z); tan_ = normalize(X * T.x + up * T.y + Z * T.z); up_ = up; tex = uv;
  dark = mix(.38, 1., smoothstep(-.05, 1.1, p.y)) * mix(.35, 1., ao); shade = lamp * vec4(at + nor * .25, 1.);
  who = vec4(how.z, ex.x, part, (mark.x > .5 ? 2. : chosen > .5 ? 1. : 0.) + mark.y * 4.); state = vec4(dying, life.w, sqrt(lv(7)) * pow(max(0., sin(t * 2.2)), 4.), clamp(now - life.x, 0., 9.));
  gl_Position = cam * vec4(at, 1.);
}`)
export const SHADE_F = HEAD + `out vec4 color; void main() { color = vec4(1.); }`
const SHADOW = `
uniform sampler2DShadow dusk; uniform float shaded;
float sunlit(vec4 s) { if (shaded < .5) return 1.; vec3 p = s.xyz * .5 + .5; vec2 e = abs(p.xy - .5); if (max(e.x, e.y) > .495 || p.z > 1.) return 1.; float v = 0., o = 1. / 1536.; p.z -= .0016;
  for (int i = 0; i < 4; i++) v += texture(dusk, vec3(p.xy + (vec2(i & 1, i >> 1) * 2. - 1.) * o * .75, p.z)); return mix(v * .25, 1., smoothstep(.40, .495, max(e.x, e.y))); }`
export const BODY_F = COMMON + `
in vec3 at, nor, tan_, up_; in vec4 skin; in vec2 tex; in vec4 shade; in float dark; flat in vec4 who; flat in vec4 state;
uniform highp sampler2D genes; uniform usampler2D code; uniform sampler2DArray hide; uniform vec2 step_; uniform float portrait; layout(location = 0) out vec4 color;   // step_: какая команда исполняется у того, за кем следим
${LIGHT}${SHADOW}
vec4 g(int k) { return texelFetch(genes, ivec2(k, int(who.x + .5)), 0); }
void main() {
  vec3 n = normalize(nor), v = normalize(eye - at), up = normalize(up_); if (dot(n, v) < 0.) n = -n; vec3 T = normalize(tan_ - n * dot(tan_, n) + 1e-6), B = cross(n, T);
  vec4 sk = g(17), look = g(18), h = texture(hide, vec3(tex, sk.x)); float part = who.z, mode = mod(who.w, 4.), mine = step(3.5, who.w), body = step(part, -.5), eyeball = step(6.5, part), alien = look.w;
  vec3 c1 = g(11).rgb, c2 = g(12).rgb, c3 = g(19).rgb, base = n; float bump = sk.w * (part > 1.5 ? .4 : 1.) * (1. - eyeball); n = normalize(n + (B * (h.r - .5) + T * (h.g - .5)) * 2. * bump);
  // Спина темнее, брюхо светлее; сверху узор рода: полосы, пятна или кольца.
  float back = dot(base, up) * .5 + .5, u = skin.x, mark_ = look.x < .5 ? smoothstep(-.15, .15, sin(u * look.y * 6.2832 + (h.b - .5) * 2.)) : look.x < 1.5 ? smoothstep(.45, .62, h.a) : look.x < 2.5 ? smoothstep(.25, .75, back + (h.b - .5) * .6) : 0.;
  vec3 c = mix(c1, c2, mark_ * .85); c = mix(c * 1.35 + .03, c, smoothstep(.10, .55, back)); c *= .55 + .75 * h.b;
  if (part < -1.5) c = mix(c, c3, smoothstep(.35, 1., u) * .7);
  // Кольца на теле это сами команды программы, от хвоста к голове.
  float cell = u * who.y; if (body > .5 && portrait > .5) { uint op = texelFetch(code, ivec2(int(clamp(cell, 0., who.y - 1.)), int(who.x + .5)), 0).r; c *= .84 + .30 * float(op) / 31.; }
  float wet = .55; vec3 glowing = vec3(0.);
  if (part > -.5) {
    if (part < .5) { c = mix(vec3(.34, .035, .022), vec3(.72, .60, .46), smoothstep(.55, 1., u)); wet = 1.; }                   // пасть: красная к корню, костяная на зубьях
    else if (part < 2.5) c = mix(c1 * .8, vec3(.66, .60, .50), smoothstep(.05, .9, u)); else if (part < 3.5) { c = vec3(.050, .055, .062); wet = 1.; }
    else if (part < 4.5) { c = mix(vec3(.045, .105, .050), vec3(.14, .20, .075), u) * (.6 + .8 * h.b); } else if (part < 6.5) c = mix(c3, c1, .4) * (.7 + .5 * h.b);
    else {                                                            // глаз: радужка с лучами, зрачок, блик
      float r = length(skin.yz), w = atan(skin.y, skin.z), ray = .72 + .28 * sin(w * 26. + sin(w * 9.) * 2.); vec3 iris = c3 * 1.6 * ray * mix(1.3, .5, smoothstep(.10, .30, r)); c = vec3(.40, .36, .30) * (1. - .6 * smoothstep(.34, .5, r));
      if (u < .12) c = mix(c1 * .8, c, smoothstep(-.05, .12, u)); if (u > 0.) { c = mix(iris, c, smoothstep(.29, .32, r)); c = mix(c, vec3(.012), smoothstep(.33, .30, r) * smoothstep(.27, .30, r)); c = mix(vec3(.006), c, smoothstep(.11, .13, r)); } wet = 2.4; } }
  if (body + step(part, -1.5) > .5) c = mix(c, mix(vec3(.40, .185, .040), vec3(.085, .030, .014), mark_) * (.40 + .8 * h.b), mine * .86);             // охра: главный род
  c = mix(c, vec3(.40, .32, .22), state.y * .6); float frost = max(winter * .5, smoothstep(1. - ice * 1.02, 1.04 - ice * 1.02, abs(up.y))) * smoothstep(-.1, .8, dot(n, up)); c = mix(c, vec3(.72, .80, .85), frost * .75);
  float day = daylight(up), sh = sunlit(shade), nl = dot(n, sun), l = clamp(nl, 0., 1.) * sh, wrap = clamp(nl * .55 + .45, 0., 1.) * mix(sh, 1., .35), ao = dark * (.60 + .40 * smoothstep(.1, .7, h.b)), fres = pow(1. - clamp(dot(n, v), 0., 1.), 4.); vec3 H = normalize(sun + v);
  day = max(day, portrait); vec3 sky_ = mix(vec3(.10, .085, .07), vec3(.16, .27, .33), .5 + .5 * dot(n, up)) * (day * .9 + .10);
  vec3 o = c * (vec3(2.5, 2.25, 1.9) * l * day + c * vec3(1.5, .95, .7) * (wrap - l * .6) * day * .8 + sky_ * 1.5) * ao;                                               // кожа чуть просвечивает своим же цветом
  float gl = pow(max(0., dot(n, H)), mix(24., 190., clamp(wet - .5, 0., 1.))); o += vec3(1., .94, .84) * gl * wet * .75 * sh * day * (.4 + .6 * h.b) + mix(horizon(reflect(-v, n)), AIR, .4) * fres * wet * .85 * ao * (day * .9 + .1);
  // Ночью у существ светятся пятна.
  float spots = smoothstep(.60, .80, h.a) * step(part, .5) * (1. - eyeball); glowing += (c3 * 1.5 + mine * vec3(.7, .36, .05)) * (spots * look.z + .05) * (1. - day) * (portrait > .5 ? 0. : 1.); glowing += vec3(.20, .75, .85) * alien * (spots * 1.6 + fres * 1.2 + .05);
  if (eyeball > .5) glowing += c3 * smoothstep(.31, .28, length(skin.yz)) * smoothstep(.12, .14, length(skin.yz)) * step(0., skin.x) * (.18 + .8 * (1. - day));
  o += glowing + vec3(.75, .16, .08) * state.z * body * exp(-pow((u - .55) / .10, 2.)) * .8;
  if (step_.y >= 0. && mode > 1.5 && body > .5) o = mix(o, vec3(1.4, 1.2, .8), .85 * exp(-pow((cell - step_.y) / .7, 2.)));
  if (mode > .5 && mode < 1.5) o *= .28;
  o = mix(o, vec3(.75, .85, .88), exp(-state.w * 2.5) * .7) * (1. - state.x * .85);
  if (portrait < .5) o = airy(o, at, up); else { o *= .95; o = pow(clamp(o * (2.51 * o + .03) / (o * (2.43 * o + .59) + .14), 0., 1.), vec3(1. / 2.2)); }
  color = vec4(o, 1.);
}`
// ---------- планета ----------
export const LAND_V = COMMON + `
in vec3 a; in float hill; uniform mat4 lamp; out vec3 dir, at; out vec4 shade; void main() { dir = a; at = a * (R + max(hill, flood * 5.)) + rift(a); shade = lamp * vec4(at, 1.); gl_Position = cam * vec4(at, 1.); }`
export const LAND_F = COMMON + `
in vec3 dir, at; in vec4 shade; uniform samplerCube ground, slope, clouds; uniform sampler2DArray hide; uniform sampler2D map; uniform vec4 dry, hit; uniform vec3 dryAt, hitAt; uniform float lagoon; uniform vec4 me; layout(location = 0) out vec4 color;
${LIGHT}${SHADOW}
vec2 square(vec3 p) { float r = sqrt(max(0., 1. - abs(p.y))), v = atan(abs(p.z), abs(p.x) + 1e-6) * .63661977 * r, u = r - v; vec2 q = p.y < 0. ? vec2(1. - v, 1. - u) : vec2(u, v); return q * (step(0., p.xz) * 2. - 1.) * .5 + .5; }
vec4 tile(vec3 p, vec3 w, float k, vec3 dx, vec3 dy) { vec4 o = vec4(0.); if (w.x > .02) o += w.x * textureGrad(hide, vec3(p.zy, k), dx.zy, dy.zy); if (w.y > .02) o += w.y * textureGrad(hide, vec3(p.xz, k), dx.xz, dy.xz); if (w.z > .02) o += w.z * textureGrad(hide, vec3(p.xy, k), dx.xy, dy.xy); return o; }
void main() {
  vec3 up = normalize(dir), v = normalize(eye - at); vec4 A = texture(ground, up), S = texture(slope, up); vec4 m = texture(map, square(up)); float d = distance(eye, at), h = (A.a - .5) / 1.4, near = 1. - smoothstep(110., 230., d);
  vec3 c = A.rgb * A.rgb, n = normalize(S.rgb * 2. - 1.), q = dir * R / 9., dx = dFdx(q), dy = dFdy(q), w = pow(abs(up), vec3(5.)); w /= w.x + w.y + w.z; float sea = flood * .32, depth = sea - h, wet = smoothstep(-.0035, .0035, depth), cav = S.a, rough = .10;
  float lat = abs(up.y), edge = lat + (c.g - c.r) * .3 + (S.r - .5) * .05, frozen = smoothstep(1.0 - ice * 1.02, 1.02 - ice * 1.02, edge) * step(.001, ice);
  if (near > 0.) {                                                   // вблизи поверх карты ложится настоящая фактура: песок, мох, камень, лёд
    float rocky = smoothstep(.10, .26, 1. - dot(n, up)), green = smoothstep(.0, .05, c.g - c.r) * (1. - rocky); float k = frozen > .5 ? 9. : wet > .5 ? 6. : rocky > .5 ? 5. : green > .5 ? 7. : 6.; vec4 t = tile(q, w, k, dx, dy), t2 = tile(q * 3.7, w, k, dx * 3.7, dy * 3.7);
    vec3 e = normalize(cross(abs(up.y) > .9 ? vec3(1., 0., 0.) : vec3(0., 1., 0.), up)), f = cross(up, e); n = normalize(n + (e * (t.r + t2.r * .6 - .8) + f * (t.g + t2.g * .6 - .8)) * 1.3 * near); c *= mix(1., (.42 + .95 * t.b) * (.70 + .55 * t2.b), near); cav *= mix(1., .5 + .7 * t.b, near); }
  float dd = R * acos(clamp(dot(up, dryAt), -1., 1.)), dust = dry.w * (1. - smoothstep(dry.z - 22., dry.z, dd + (c.r - c.b) * 40.)); c = mix(c, vec3(.52, .33, .16) * (.55 + .6 * cav), dust * .85);
  c = mix(c, vec3(.76, .83, .88) * (.7 + .4 * cav), max(winter * .55 * smoothstep(.5, .9, dot(n, up)), frozen)); rough += frozen * .5;
  float day = daylight(up), sh = sunlit(shade), cloud = texture(clouds, normalize(up + sun * .05)).r * (1. - rise), l = max(0., dot(n, sun)) * sh * (1. - cloud * .55); c *= 1. - clamp(m.a, 0., 1.) * .35;                          // мягкая тень под существами
  vec3 amb = mix(vec3(.10, .085, .07), vec3(.16, .27, .33), .5 + .5 * dot(n, up)) * (day * .85 + .09); vec3 o = c * (vec3(2.6, 2.3, 1.9) * l * day + amb * 1.25 * cav);
  if (wet > 0. && frozen < .99) {                                    // вода: рябь, дно на мелководье, солнечная дорожка, пена у берега
    vec3 e = normalize(cross(abs(up.y) > .9 ? vec3(1., 0., 0.) : vec3(0., 1., 0.), up)), f = cross(up, e); vec4 a = tile(q * .8 + now * .012, w, 8., dx * .8, dy * .8), b = tile(q * 2.3 - now * .021, w, 8., dx * 2.3, dy * 2.3); float calm = mix(.16, .5, near); vec3 k = normalize(up + (e * (a.r + b.r - 1.) + f * (a.g + b.g - 1.)) * calm);
    float fres = .03 + .97 * pow(1. - max(0., dot(k, v)), 5.), deep = 1. - exp(-depth * 13.); vec3 body = mix(vec3(.030, .175, .185), vec3(.006, .040, .066), smoothstep(.0, .28, depth)) * (.25 + 1.1 * max(0., dot(up, sun)) * day * (1. - cloud * .5) + .10 * day);
    vec3 w_ = mix(o * vec3(.45, .75, .75), body, deep); w_ = mix(w_, mix(horizon(reflect(-v, k)), AIR * .55, .5) * (day * .9 + .06), min(.8, fres)); float g = pow(max(0., dot(k, normalize(sun + v))), mix(90., 260., near)); w_ += vec3(1., .86, .62) * g * 1.7 * sh * day * (1. - cloud);
    float foam = smoothstep(.020, .0, depth) * smoothstep(.35, .75, b.b + .25 * sin(depth * 420. - now * 1.6)); w_ += vec3(.55, .62, .62) * foam * (day * .8 + .05) * .7; o = mix(o, w_, wet * (1. - frozen)); }
  if (frozen > .01) o += vec3(.9, .97, 1.) * pow(max(0., dot(n, normalize(sun + v))), 40.) * frozen * .35 * day * sh;
  o += vec3(1.5, .62, .16) * smoothstep(.30, .75, m.r) * m.a * pow(1. - day, 5.) * (.10 + 2.2 * smoothstep(.55, .85, texture(hide, vec3(up.xz * 26., 1.)).a)) * (1. - cloud);                                                                   // ночные огни главного рода
  if (split > .05) { float s = min(abs(at.x - rift(up).x), abs(at.z - rift(up).z)); o = mix(o, vec3(.05, .03, .025), exp(-s * .22) * .8 * min(1., split * .2)); o += vec3(3.2, .85, .12) * exp(-s * (.55 + .5 * cav)) * min(1., split * .3); }
  if (lagoon > -.5 && split < .05) { vec2 s = up.xz * R * (vec2(mod(lagoon, 2.), floor(lagoon / 2.)) * 2. - 1.); float e = min(s.x > -2. ? abs(s.y) + max(0., -s.x) * 9. : 99., s.y > -2. ? abs(s.x) + max(0., -s.y) * 9. : 99.); o += (o * .5 + vec3(.05, .07, .065) * daylight(up)) * (1. - smoothstep(.1, 1.9, e)) * .7; }
  if (me.w > 0.) o += vec3(1., .62, .2) * .55 * (1. - smoothstep(.12, .42, abs(R * acos(clamp(dot(up, me.xyz), -1., 1.)) - me.w)));                                                                  // кольцо под главой рода
  if (hit.w > 0. && hit.w < 9.) { float s = R * acos(clamp(dot(up, hitAt), -1., 1.)), r = hit.z * (1. - exp(-hit.w * 1.3)) * 1.3; o = mix(o, vec3(.02), (1. - smoothstep(hit.z * .35, hit.z, s + cav * 14.)) * .85 * smoothstep(9., 4., hit.w)); o += vec3(3., 1.1, .25) * (exp(-s * .16) * exp(-hit.w * .5) + exp(-pow((s - r) / 2.2, 2.)) * exp(-hit.w * 1.2)); }
  color = vec4(airy(o, at, up), 1.);
}`
// Срез планеты, когда она раскололась: корка, мантия, раскалённое ядро.
export const CUT_V = COMMON + `in vec3 a; in vec3 nn; out vec3 at, flat_; void main() { flat_ = a; at = a * R + normalize(vec3(nn.x, 0., nn.z)) * split; gl_Position = cam * vec4(at, 1.); }`
export const CUT_F = COMMON + NOISE + `in vec3 at, flat_; layout(location = 0) out vec4 color; void main() { float r = length(flat_), a = fbm(flat_ * 7. + 3.), b = 1. - abs(fbm(flat_ * 11. + vec3(0., now * .02, 0.))) * 4.; float hot = smoothstep(1.0, .30, r + a * .35);
  vec3 c = mix(vec3(.055, .036, .030), vec3(1.5, .34, .045), smoothstep(.25, .75, hot)); c = mix(c, vec3(4.2, 2.2, .7), smoothstep(.72, 1., hot)); c += vec3(2.2, .50, .06) * pow(max(0., b), 6.) * smoothstep(1.02, .7, r); c *= .75 + .8 * a; c = mix(c, vec3(.03, .024, .022), smoothstep(.955, .975, r + a * .02)); color = vec4(max(c, 0.), 1.); }`
// Облака: отдельный слой над существами, у них есть тень. На землю они не ложатся, поэтому картинка чёткая.
export const CLOUD_V = COMMON + `in vec3 a; out vec3 dir, at; void main() { dir = a; at = a * (R + 17.) + rift(a); gl_Position = cam * vec4(at, 1.); }`
export const CLOUD_F = COMMON + `in vec3 dir, at; uniform samplerCube clouds; layout(location = 0) out vec4 color; ${LIGHT}
void main() { vec3 up = normalize(dir); float s = sin(now * .0035), c = cos(now * .0035); mat3 spin = mat3(c, 0., s, 0., 1., 0., -s, 0., c); float k = texture(clouds, spin * up).r, lit = k - texture(clouds, spin * normalize(up + sun * .022)).r; vec3 v = normalize(eye - at);
  float day = daylight(up), a = k * .62 * (1. - rise) * smoothstep(.02, .30, dot(up, v)) * (1. - min(1., split * .15) * .6); vec3 o = vec3(.92, .95, .97) * (.55 + .5 * max(0., dot(up, sun)) + lit * 1.3) * (day * 1.05 + .015); o = mix(o, vec3(1.1, .55, .28), exp(-pow((dot(up, sun) - .04) * 6., 2.)) * .5 * day); color = vec4(o * a, a);
  if (gamma > .002) { float w = up.x * 3.1 + sin(up.y * 5. + now * .3) * .7 + sin(up.z * 7. - now * .21) * .45, veil = pow(abs(sin(w * 2.4 + texture(clouds, spin * up.zxy).r * 2.6)), 9.), rim = pow(1. - clamp(dot(up, v), 0., 1.), 2.); color.rgb += gamma * (mix(vec3(.10, .95, .62), vec3(.55, .28, 1.), .5 + .5 * sin(w * 1.3)) * (veil * (.35 + 1.2 * rim)) * (.7 + .3 * sin(now * 3. + w * 4.)) + vec3(.18, .30, .55) * rim * .4) * .62 * smoothstep(.0, .34, dot(up, v)) * (1. - rise); } }`
// ---------- небо ----------
export const SKY_F = COMMON + `in vec2 uv; uniform mat4 back; uniform samplerCube space; uniform vec3 moon; layout(location = 0) out vec4 color; ${LIGHT}
void main() { vec4 w = back * vec4(uv * 2. - 1., 1., 1.); vec3 d = normalize(w.xyz / w.w - eye), up = normalize(eye); vec3 c = texture(space, d).rgb; c *= c * 2.2; c /= 1. + dot(c, vec3(.9)) * 2.2;
  float b = -dot(eye, d); vec3 p = eye + d * max(b, 0.); float h = max(0., length(p) - R), day = smoothstep(-.55, .75, dot(normalize(p), sun)); vec3 glow = mix(DUSK, AIR * 1.5, smoothstep(.05, .5, day)) * (exp(-h / 2.6) * .85 + exp(-h / 9.) * .30 + exp(-h / 30.) * .05) * day;
  float dip = R / length(eye), lift = dot(d, up) + sqrt(max(0., 1. - dip * dip)), haze = exp(-max(0., lift) * 7.); vec3 low = mix(c * 1.1 + vec3(.004, .015, .024), horizon(d) * 1.15, clamp(haze, 0., 1.)); c = mix(c + glow, low, rise);
  float s = dot(d, sun); c += vec3(1., .80, .52) * (pow(max(0., s), 900.) * 14. + pow(max(0., s), 60.) * .22 + pow(max(0., s), 9.) * .05) * smoothstep(-.02, .03, b < 0. ? 1. : length(p) - R);
  color = vec4(c, 1.); }`
export const STAR_V = COMMON + `in vec4 star; in vec3 tone; uniform float px; out vec3 ink; void main() { float tw = .82 + .18 * sin(now * (1. + fract(star.w * 91.)) * 2. + star.w * 300.); gl_Position = cam * vec4(eye + star.xyz * 900., 1.); gl_PointSize = max(1.6, star.w * px); float low = dot(star.xyz, normalize(eye)); ink = tone * tw * mix(1., .75 * smoothstep(-.12, .45, low), rise); }`
export const STAR_F = HEAD + `in vec3 ink; layout(location = 0) out vec4 color; void main() { vec2 q = gl_PointCoord * 2. - 1.; float d = dot(q, q), k = exp(-d * 11.) * 1.3 + .10 * max(0., 1. - d) * exp(-min(abs(q.x), abs(q.y)) * 22.); color = vec4(ink * k, 0.); }`
// Луна: квадрат, на нём шар с кратерами.
export const MOON_V = COMMON + `in vec3 a; uniform vec3 moon, right, top; out vec2 q; void main() { q = a.xy * 1.1; gl_Position = cam * vec4(moon + (right * a.x + top * a.y) * 1.1 * 52., 1.); }`
export const MOON_F = COMMON + NOISE + `in vec2 q; uniform vec3 moon, right, top; layout(location = 0) out vec4 color;
float pit(vec3 p) { float h = 0., a = 1.; for (int k = 0; k < 3; k++) { vec3 i = floor(p); float best = 9.; for (int j = 0; j < 27; j++) { ivec3 o = ivec3(j % 3, j / 3 % 3, j / 9) - 1; int s = hash3(ivec3(i) + o); best = min(best, length(i + vec3(o) + .5 + (vec3(s & 255, s >> 8 & 255, s >> 16 & 255) / 255. - .5) * .8 - p) / (.25 + .3 * float(s >> 24 & 63) / 63.)); } h += a * (smoothstep(.55, .95, best) * .8 - .8 + .5 * exp(-pow((best - 1.) * 5., 2.))); p *= 2.1; a *= .42; } return h; }
void main() { float r = dot(q, q); if (r > 1.) discard; vec3 f = cross(right, top), n = right * q.x + top * q.y + f * sqrt(1. - r), s = normalize(cross(n, f + .01)), t = cross(n, s), p = n * 2.3; float e = .02, h = pit(p), hx = pit(p + s * e), hy = pit(p + t * e); vec3 k = normalize(n - (s * (hx - h) + t * (hy - h)) / e * .10);
  float l = max(0., dot(k, sun)), sea = smoothstep(-.1, .2, fbm(n * 1.6 + 4.)); vec3 c = mix(vec3(.42, .40, .37), vec3(.20, .20, .21), sea) * (.9 + .25 * h); vec3 o = c * (l * vec3(1.7, 1.6, 1.4) + vec3(.012, .022, .03)); float a = smoothstep(1., .97, r); color = vec4(o * a, a * mix(1., clamp(dot(o, vec3(1.6)), 0., 1.), rise)); }`   // с земли тёмная часть луны тает в небе

// ---------- точки и дуги ----------
export const DUST_V = COMMON + `
in vec3 from; in vec3 to; in vec4 tone; in vec4 time;   // tone: цвет, размер; time: начало, длительность, вид, случайность
uniform vec3 right, top; uniform float px; out vec4 ink; flat out float kind; out float dim;
void main() {
  kind = time.z; float s = time.w, q = (now - time.x) / time.y; vec3 p; float size = tone.w, a = 1.;
  if (kind < .5) {                                                  // пыльца и снег живут в кубе вокруг глаза
    vec3 box = vec3(130.), base = from * box + vec3(sin(now * .13 + s * 60.), cos(now * .1 + s * 40.), sin(now * .09 + s * 90.)) * 3.; float snow = max(winter, min(1., ice * 1.6));
    vec3 fall = -normalize(eye) * now * 5. * snow; p = eye + mod(base + fall - eye, box) - box * .5; a = smoothstep(65., 35., distance(p, eye)) * smoothstep(3., 10., distance(p, eye)) * (.30 + snow * .6) * rise; if (length(p) < R) a = 0.;
  } else if (q < 0. || q > 1.) { gl_Position = vec4(2., 2., 2., 1.); gl_PointSize = 0.; return; }
  else if (kind < 1.5) { vec3 up = normalize(from), side = normalize(cross(up, vec3(.3, .8, .52))); p = from + up * (2. + q * (16. + s * 14.)) + (side * sin(now * 2. + s * 50.) + cross(up, side) * cos(now * 1.7 + s * 30.)) * (1. + q * 2.) * (.4 + s); a = (1. - q) * smoothstep(0., .1, q); }
  else if (kind < 2.5) { float e = q * q * (3. - 2. * q), L = distance(from, to); p = mix(from, to, e); p = normalize(p) * (mix(length(from), length(to), e) + sin(q * 3.1416) * (5. + L * .35) + 5.); a = smoothstep(0., .08, q) * smoothstep(1., .9, q); }
  else { p = from + to * (1. - exp(-q * 3.)) - normalize(from) * q * q * 22.; a = (1. - q) * (1. - q); }
  ink = vec4(tone.rgb, a); gl_Position = cam * vec4(p + rift(p), 1.); gl_PointSize = clamp(size * px / max(1., gl_Position.w), 1.2, 90.); dim = min(1., size * px / max(1., gl_Position.w) / 1.2);
}`
export const DUST_F = HEAD + `in vec4 ink; flat in float kind; in float dim; layout(location = 0) out vec4 color;
void main() { vec2 q = gl_PointCoord * 2. - 1.; float d = dot(q, q); if (d > 1.) discard; float s = kind > .5 && kind < 1.5 ? smoothstep(1., .75, d) * (.08 + .6 * smoothstep(.45, .85, d)) : smoothstep(1., .3, d), k = s * ink.a * dim; color = vec4(ink.rgb * k, k * step(max(ink.r, ink.g), 1.01)); }`
// Щупальце паразита: светящаяся дуга к хозяину, по ней бегут чужие команды.
export const ARC_V = COMMON + `
in vec2 a; in vec3 from; in vec3 to; in vec2 on; uniform vec3 right; out vec2 q; out float glow;
vec3 path(float t) { float L = distance(from, to); vec3 p = mix(from, to, t), up = normalize(p), s = normalize(cross(up, to - from + .01)); return p + up * (7. + sin(t * 3.1416) * (4. + L * .3)) * mix(1., .75, t) + s * sin(t * 9. - now * 2.4 + on.y * 40.) * .55 * sin(t * 3.1416); }
void main() { vec3 p = path(a.x), d = path(a.x + .02) - path(a.x - .02), s = normalize(cross(d, eye - p)); float far = distance(eye, p); vec3 at = p + s * a.y * max(.13 * (1. - .5 * a.x), far * .0009) + rift(p); q = a; glow = on.x; gl_Position = cam * vec4(at, 1.); }`
export const ARC_F = COMMON + `in vec2 q; in float glow; layout(location = 0) out vec4 color; void main() { float k = (1. - q.y * q.y) * glow * mix(.42, 1., rise) * (.6 + .6 * pow(.5 + .5 * sin(q.x * 40. - now * 9.), 4.)); color = vec4(vec3(1.5, .16, .08) * k, k * .6); }`

// ---------- последний проход ----------
export const DOWN_F = `#version 300 es
precision highp float; uniform sampler2D src; uniform vec2 px; uniform float first; in vec2 uv; out vec4 color;
void main() { vec3 c = vec3(0.); for (int i = 0; i < 4; i++) c += min(vec3(9.), texture(src, uv + (vec2(i & 1, i >> 1) * 2. - 1.) * px * .75).rgb); c *= .25; if (first > .5) { float l = max(c.r, max(c.g, c.b)); c *= smoothstep(.9, 2.2, l); } color = vec4(c, 1.); }`
export const UP_F = `#version 300 es
precision highp float; uniform sampler2D src; uniform vec2 px; in vec2 uv; out vec4 color;
void main() { vec3 c = texture(src, uv).rgb * 4.; for (int i = 0; i < 4; i++) { vec2 d = vec2(i & 1, i >> 1) * 2. - 1.; c += texture(src, uv + d * px).rgb + 2. * texture(src, uv + vec2(i < 2 ? d.x : 0., i < 2 ? 0. : d.x) * px * 1.4).rgb; } color = vec4(c / 16., 1.); }`
// Резкость вместо размытия: контраст с четырьмя соседями, без ореолов.
export const LOOK_F = `#version 300 es
precision highp float; uniform sampler2D src, glow; uniform float now, flash, crisp; uniform vec2 px; in vec2 uv; out vec4 color;
vec3 film(vec3 x) { x *= .92; return clamp(x * (2.51 * x + .03) / (x * (2.43 * x + .59) + .14), 0., 1.); }
void main() {
  vec3 c = film(texture(src, uv).rgb + texture(glow, uv).rgb * .22 + flash), a = film(texture(src, uv + vec2(px.x, 0.)).rgb), b = film(texture(src, uv - vec2(px.x, 0.)).rgb), d = film(texture(src, uv + vec2(0., px.y)).rgb), e = film(texture(src, uv - vec2(0., px.y)).rgb);
  vec3 lo = min(c, min(min(a, b), min(d, e))), hi = max(c, max(max(a, b), max(d, e))); c = clamp(c + (c * 4. - a - b - d - e) * crisp, lo, hi);
  vec2 q = uv - .5; c *= 1. - dot(q, q) * .30; c = pow(c, vec3(1. / 2.2)); color = vec4(c + (fract(sin(dot(uv * 917. + fract(now), vec2(12.9898, 78.233))) * 43758.5) - .5) * .010, 1.); }`
