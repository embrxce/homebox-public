// Переходы со стартового экрана: умение агента последней игры.
// Ролики лежат в fx/: сверху цвет, снизу прозрачность. Кадры из самой игры в git не хранятся: без ролика будет вспышка в цветах агента.
const FX = (() => {
  const CLIPS = {
    Clove: {src: 'clove', swap: 2.25, home: 'center', shot: .55},
    Sova: {src: 'sova', swap: .95, front: true, spread: 1.2},
    Phoenix: {src: 'phoenix', swap: .5, fly: [.0484, .0611, .30]},   // fly: где шар в начале ролика (доли половины кадра от центра) и сколько летит от клика
    Neon: {src: 'neon', swap: 1.02, game: true},
    Reyna: {src: 'reyna', swap: .85, fly: [-.105, .374, .55]},
    Jett: {src: 'jett', swap: .4, fly: [.017, -.278, .14]},
    Omen: {src: 'omen', swap: .93, game: true},
    Skye: {src: 'skye', swap: .55, fly: [-.077, -.019, .32]},
    'KAY/O': {src: 'kayo', swap: .55, fly: [.031, -.039, .32]},
    Breach: {src: 'breach', swap: .55, fly: [-.194, -.039, .32]},
    Yoru: {src: 'yoru', swap: 1.28, game: true},
    Gekko: {src: 'gekko', swap: .7, fly: [0, 0, .3]},
    Viper: {src: 'viper', swap: .52},
    Vyse: {src: 'vyse', swap: .55, fly: [-.268, .18, .32]},
    Iso: {src: 'iso', swap: .95, fly: [0, -.319, .3]},
    Astra: {src: 'astra', swap: .8, fly: [0, -.037, .34]},
    Deadlock: {src: 'deadlock', swap: 1.42, game: true},
    Fade: {src: 'fade', swap: 1.2, game: true},
    Harbor: {src: 'harbor', swap: 1.03, game: true},
    Waylay: {src: 'waylay', swap: .5, game: true},
    Tejo: {src: 'tejo', swap: 1.38, game: true},
    Miks: {src: 'miks', swap: 1, fly: [0, 0, .27]},
    Veto: {src: 'veto', swap: .77, game: true},
    Sage: {src: 'sage', swap: 1.3, game: true},
    Cypher: {src: 'cypher', swap: 1.05, fly: [0, 0, .26]},
    Killjoy: {src: 'killjoy', swap: .95, fly: [0, 0, .33]},
    Chamber: {src: 'chamber', swap: .27, game: true},
    Hush: {src: 'hush', swap: .55, fly: [.005, .465, .32]},
    Raze: {src: 'raze', swap: 1.77, game: true},   // game: целые кадры игры, раскрываются кругом от клика
    Brimstone: {src: 'brimstone', swap: .6, fly: [0, null, .36, .1]},   // луч во всю высоту: летит только по горизонтали
  };
  const VS = `#version 300 es
  in vec2 p; out vec2 q; void main(){ q = p; gl_Position = vec4(p, 0, 1); }`;
  const CLIP = `#version 300 es
  precision highp float; in vec2 q; out vec4 o; uniform sampler2D v; uniform vec4 box; uniform float flip; uniform vec3 open;
  void main(){ vec2 u = (q - box.xy) / box.zw; u.x *= flip; u = u * .5 + .5; if (any(lessThan(u, vec2(0))) || any(greaterThan(u, vec2(1)))) { o = vec4(0); return; }
    float y = clamp(u.y, .001, .999) * .5; vec3 c = texture(v, vec2(u.x, .5 + y)).rgb; float a = texture(v, vec2(u.x, y)).r; o = vec4(min(c, vec3(1)), clamp((a - .012) / .976, 0., 1.)); if (open.z > 0.) o *= 1. - smoothstep(open.z * .82, open.z, distance(gl_FragCoord.xy, open.xy)); }`;
  const NOISE = `#version 300 es
  precision highp float; in vec2 q; out vec4 o; uniform vec2 res, at; uniform float t, T; uniform vec3 A, B;
  float h1(vec2 p){ p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
  float n2(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*f*(f*(f*6.-15.)+10.); return mix(mix(h1(i), h1(i+vec2(1,0)), f.x), mix(h1(i+vec2(0,1)), h1(i+vec2(1,1)), f.x), f.y); }
  float fbm(vec2 p){ float s = 0., a = .5; for (int i = 0; i < 6; i++) { s += a * n2(p); p = mat2(1.6, 1.2, -1.2, 1.6) * p + 7.3; a *= .5; } return s; }
  `;
  const FRAG = {
    // запасная вспышка в цветах агента
    flash: `void main(){ vec2 p = (q * .5 + .5) * res, d = (p - at) / res.y; float r = length(d), a = atan(d.y, d.x), far = length(max(at, res - at)) / res.y, k = clamp((t - .25) / .6, 0., 1.);
      float R = far * 1.3 * (1. - pow(1. - k, 2.4)), w = fbm(vec2(cos(a), sin(a)) * 3. + t * 1.5 + r), e = R * (.85 + .3 * w) - r, al = smoothstep(-.01, .06, e), h = clamp(e / (.1 + R * .4), 0., 1.); vec3 c = mix(A, B, smoothstep(0., .5, h)); c = mix(c, vec3(1), smoothstep(.45, .95, h));
      float b = clamp((t - .95) / .8, 0., 1.); al *= 1. - smoothstep(0., 1., b * 1.7 - .7 * (1. - r / far)); o = vec4(c * al, al); }`,
  };
  let gl, cv, busy = false; const ready = {}, progs = {};
  function boot() {
    if (cv) return !!gl; cv = document.createElement('canvas'); cv.id = 'fx'; cv.setAttribute('aria-hidden', 'true'); document.body.append(cv);
    gl = cv.getContext('webgl2', {premultipliedAlpha: true, alpha: true, antialias: false}); if (!gl) return false;
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW); return true;
  }
  function prog(k, src) {
    if (progs[k]) return progs[k]; const p = gl.createProgram();
    for (const [t, s] of [[gl.VERTEX_SHADER, VS], [gl.FRAGMENT_SHADER, src]]) { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); if (!gl.getShaderParameter(x, gl.COMPILE_STATUS)) throw Error(k + ': ' + gl.getShaderInfoLog(x)); gl.attachShader(p, x); }
    gl.bindAttribLocation(p, 0, 'p'); gl.linkProgram(p); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    return progs[k] = {p, u: n => gl.getUniformLocation(p, n)};
  }
  const size = s => { cv.width = Math.round(innerWidth * s); cv.height = Math.round(innerHeight * s); gl.viewport(0, 0, cv.width, cv.height); };
  // --- загрузка заранее, чтобы клик сработал сразу
  function load(agent) {
    return ready[agent] ||= (async () => {
      if (!boot()) throw Error('нет WebGL'); const a = {}; let c = CLIPS[agent];
      if (c) {
        const [v, f] = await Promise.all([fetch(`/fx/${c.src}.mp4`), c.front ? fetch(`/fx/${c.src}.json`) : null]);
        if (v.ok) {
          a.clip = c; a.video = document.createElement('video'); Object.assign(a.video, {muted: true, playsInline: true, preload: 'auto', src: URL.createObjectURL(await v.blob())}); if (f) a.front = await f.json();
          await new Promise((ok, no) => { a.video.oncanplaythrough = ok; a.video.onerror = no; a.video.load(); });
        }
      }
      if (!a.clip) prog('flash', NOISE + FRAG.flash);
      const b = await fetch(`/fx/${a.clip ? c.src : 'flash'}.mp3`).then(r => r.ok ? r.blob() : null).catch(() => null);
      if (b) { a.audio = new Audio(URL.createObjectURL(b)); a.audio.preload = 'auto'; a.audio.volume = .55; } return a;
    })();
  }
  const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255);
  // open() открывает новую страницу под стартовым экраном
  async function play(agent, x, y, home, open, colors) {
    if (busy) return; let a; const slow = new Promise(f => setTimeout(f, 2500)); try { a = await Promise.race([load(agent), slow]); } catch { a = null; } if (!a) return open();
    busy = true; const xh = document.querySelector('#xh'), W = innerWidth, H = innerHeight, c = a.clip; let opened = false, off = false; home.classList.add('fx');
    const swap = () => { if (!opened) { opened = true; xh.classList.remove('on'); open(); } }, stop = ev => { if (ev.key == 'Escape') off = true; }; addEventListener('keydown', stop);
    try {
      if (c && c.home == 'center' && xh.classList.contains('on')) { const m = xh.animate([{transform: `translate(${x}px,${y}px)`}, {transform: `translate(${W / 2}px,${H / 2}px)`}], {duration: 320, easing: 'cubic-bezier(.3,0,.1,1)', fill: 'forwards'}); setTimeout(() => { xh.classList.remove('on'); m.cancel(); }, 320 + (c.shot + .05) * 1000); }
      else if (!c) xh.classList.remove('on');
      if (a.audio) { a.audio.currentTime = 0; a.audio.play().catch(() => {}); }
      await (c ? clip(a, c, x, y, home, swap, () => off) : shader(x, y, swap, () => off, colors, home));
    } finally { swap(); removeEventListener('keydown', stop); xh.classList.remove('on'); if (off && a.audio) a.audio.pause(); await new Promise(requestAnimationFrame); home.style.setProperty('transition', 'none'); home.classList.remove('fx'); home.style.removeProperty('--cut'); void home.offsetWidth; requestAnimationFrame(() => home.style.removeProperty('transition')); cv.style.display = 'none'; busy = false; }
  }
  function clip(a, c, x, y, home, swap, off) {
    return new Promise(done => {
      const v = a.video, P = prog('clip', CLIP), W = innerWidth, H = innerHeight, k = Math.max(W / 1920, H / 1080) * (c.spread || 1), bw = 960 * k, bh = 540 * k;   // половины размера ролика на экране
      let cx = W / 2, cy = H / 2, flip = 1; if (c.spread) { const mx = Math.max(0, bw - W / 2), my = Math.max(0, bh - H / 2); cx += (Math.random() * 2 - 1) * Math.min(mx, W * .3); cy += (Math.random() * 2 - 1) * my; flip = Math.random() < .5 ? -1 : 1; }
      size(Math.min(devicePixelRatio || 1, 1920 / W)); cv.style.display = 'block'; gl.useProgram(P.p); const tex = a.tex ||= gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, tex); for (const [p, x] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, p, x);
      const box = P.u('box'), put = (dx, dy) => gl.uniform4f(box, (cx + dx) / W * 2 - 1, 1 - (cy + dy) / H * 2, bw / (W / 2), bh / (H / 2)); put(0, 0); gl.uniform1f(P.u('flip'), flip); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
      const frame = (_, meta) => {
        const t = meta ? meta.mediaTime : v.currentTime; if (off()) { v.pause(); return done(); }
        if (c.fly) { const [fx, fy, d, hold = 0] = c.fly, k = 1 - Math.min(1, Math.max(0, t - hold) / (d - hold)), e = k * k * (3 - 2 * k); put((x - cx - fx * bw) * e, fy === null ? 0 : (y - cy + fy * bh) * e); }
        if (c.game) { const r = cv.width / W, k = Math.min(1, t / .24); gl.uniform3f(P.u('open'), x * r, (H - y) * r, k < 1 ? Math.max(1, Math.hypot(Math.max(x, W - x), Math.max(y, H - y)) * r * 1.25 * (1 - (1 - k) ** 2.2)) : 0); } else gl.uniform3f(P.u('open'), 0, 0, 0);   // game: целые кадры игры, раскрываются кругом от клика
        gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, v); gl.drawArrays(gl.TRIANGLES, 0, 3);
        if (t >= c.swap) swap();
        if (c.front) { const f = a.front[Math.round(t * 60)]; if (f) home.style.setProperty('--cut', `path(evenodd,"M0 0H${W}V${H}H0ZM${f.map(([x, y]) => `${(cx + x * flip * bw).toFixed(1)} ${(cy - y * bw).toFixed(1)}`).join('L')}Z")`); else if (t > c.swap + .3) home.style.setProperty('--cut', 'inset(50%)'); }
        else if (t >= c.swap) home.style.setProperty('--cut', 'inset(50%)');
        if (v.ended || t >= v.duration - .02) return done(); next();
      };
      const next = () => v.requestVideoFrameCallback ? v.requestVideoFrameCallback(frame) : requestAnimationFrame(() => frame()); v.onended = () => done(); v.currentTime = 0; next(); v.play().catch(() => done());
    });
  }
  function shader(x, y, swap, off, colors, home) {
    const sw = .9, T = 1.8, P = prog('flash', NOISE + FRAG.flash); size(Math.min(1, 1600 / innerWidth)); cv.style.display = 'block'; gl.useProgram(P.p); const s = cv.width / innerWidth;
    gl.uniform2f(P.u('res'), cv.width, cv.height); gl.uniform2f(P.u('at'), x * s, cv.height - y * s); gl.uniform1f(P.u('T'), T); gl.uniform3fv(P.u('A'), rgb(colors[0])); gl.uniform3fv(P.u('B'), rgb(colors[1])); const t0 = performance.now(), U = P.u('t');
    return new Promise(done => { const f = now => { const t = (now - t0) / 1000; gl.uniform1f(U, Math.max(0, t)); gl.drawArrays(gl.TRIANGLES, 0, 3); if (t >= sw) { swap(); home.style.setProperty('--cut', 'inset(50%)'); } if (t >= T || off()) return done(); requestAnimationFrame(f); }; requestAnimationFrame(f); });
  }
  return {load: a => load(a).catch(() => {}), play, get busy() { return busy; }, clips: Object.keys(CLIPS)};
})();
