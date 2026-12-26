// Draws the fibers and dots. Nothing else is drawn: the black hole is the ring of dots, orbiting an empty middle,
// with the far side of the ring bent up and over the way gravity bends light.
const PULL = 1.8;
const CAMERA = `
uniform vec3 uEye; uniform mat3 uView; uniform vec2 uLens; uniform float uTurn, uUnder; // rows of uView are right, up, forward
vec3 place(vec3 p, float spin){
  float a = spin * uTurn, s = sin(a), o = cos(a); p = vec3(p.x * o - p.z * s, p.y, p.x * s + p.z * o);
  vec3 v = uView * (p - uEye), h = uView * (-uEye);
  if (v.z > h.z && h.z > 0.5) { // behind the hole: the light bends around it
    vec2 c = h.xy / h.z, d = v.xy / v.z - c; float b = length(d) + 1e-5;
    float e = ${(2 * PULL).toFixed(3)} * (v.z - h.z) / (h.z * v.z);
    float bent = 0.5 * (b + uUnder * sqrt(b * b + 4.0 * e));
    v.xy = (c + d / b * bent) * v.z;
    if (uUnder < 0.0 && -bent * h.z < 3.8) v.z = -1.0; // squeezed into the middle, too faint to see
  } else if (uUnder < 0.0) v.z = -1.0; // only what is behind has a second image
  return v;
}
vec4 project(vec3 v){ return vec4(v.xy * uLens, (v.z - 0.1) , v.z); }`;
// Empty space stays see-through, so the page behind it shows: black here, KARG's own background inside KARG.
// Millions of overlapping dots add up to far more light than a screen can show. This dims the total but keeps its color.
const TONE_VS = `#version 300 es
out vec2 uv; void main(){ vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); uv = p; gl_Position = vec4(p * 2.0 - 1.0, 0, 1); }`;
const TONE_FS = `#version 300 es
precision highp float; in vec2 uv; uniform sampler2D uTex; out vec4 o;
void main(){ vec3 c = texture(uTex, uv).rgb; float l = max(c.r, max(c.g, c.b)) + 1e-5, k = l < 0.7 ? l : 1.0 - 0.3 * exp(-(l - 0.7) * 2.0);
  o = vec4(mix(c / l * k, vec3(k), 0.5 * smoothstep(1.0, 8.0, l)), min(1.0, k)); }`;
const DOT_VS = `#version 300 es
precision highp float; ${CAMERA}
layout(location=0) in vec3 aPos; layout(location=1) in vec4 aRgb; layout(location=2) in float aSize; layout(location=3) in float aTime; layout(location=4) in float aShow; layout(location=5) in float aSpin;
uniform float uNow, uScale, uMin, uGain, uFloor; out vec4 c;
void main(){
  vec3 v = place(aPos, aSpin); gl_Position = project(v);
  float born = 1.0 - smoothstep(uNow, uNow + 0.004, aTime);
  if (born < 0.01) { gl_Position = vec4(2, 2, 2, 1); return; }
  float px = aSize * uScale / max(v.z, 0.2);
  // Far dots keep a visible size and fade instead, which keeps millions of them from flickering.
  float fade = min(1.0, px / uMin); gl_PointSize = clamp(max(px, uMin), 1.0, 90.0);
  c = vec4(aRgb.rgb, max(aRgb.a * born * fade * uGain, uFloor * step(uGain, 0.99)) * aShow);
  if (c.a < min(0.004, uFloor * 0.5) || v.z < 0.1) gl_Position = vec4(2, 2, 2, 1);
}`;
const DOT_FS = `#version 300 es
precision mediump float; in vec4 c; out vec4 o;
void main(){ float r = length(gl_PointCoord - 0.5) * 2.0; if (r > 1.0) discard;
  float core = smoothstep(0.42, 0.24, r), glow = pow(1.0 - r, 2.6) * 0.34;
  vec3 l = mix(c.rgb, vec3(1), core * 0.14) * (core + glow) * c.a; o = vec4(l, max(l.r, max(l.g, l.b))); }`;
const LINE_VS = `#version 300 es
precision highp float; ${CAMERA}
layout(location=0) in vec3 aPos; layout(location=1) in vec4 aRgb; layout(location=2) in vec3 aMeta; layout(location=4) in float aShow; layout(location=5) in float aSpin;
uniform float uNow, uTime, uGain; out vec4 c;
void main(){
  vec3 v = place(aPos, aSpin); gl_Position = project(v);
  float born = 1.0 - smoothstep(uNow, uNow + 0.004, aMeta.y), s = fract(aMeta.x * 0.8 - uTime * 0.045 + aMeta.z * 7.0);
  c = vec4(aRgb.rgb, aRgb.a * aShow * born * uGain * (1.0 + 2.2 * smoothstep(0.93, 1.0, s)));
}`;
const LINE_FS = `#version 300 es
precision mediump float; in vec4 c; out vec4 o; void main(){ vec3 l = c.rgb * c.a; o = vec4(l, max(l.r, max(l.g, l.b))); }`;

export function createMap(canvas) {
  const gl = canvas.getContext('webgl2', { antialias: false, alpha: true, premultipliedAlpha: true, powerPreference: 'high-performance' });
  if (!gl) return null;
  const program = (vs, fs) => {
    const p = gl.createProgram();
    for (const [t, s] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); if (!gl.getShaderParameter(x, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(x)); gl.attachShader(p, x); }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    const u = {};
    for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) { const n = gl.getActiveUniform(p, i).name; u[n] = gl.getUniformLocation(p, n); }
    return { p, u };
  };
  const dots = program(DOT_VS, DOT_FS), lines = program(LINE_VS, LINE_FS);
  const wide = !!gl.getExtension('EXT_color_buffer_float'), tone = wide && program(TONE_VS, TONE_FS), none = gl.createVertexArray(), tex = gl.createTexture(), target = gl.createFramebuffer();
  let tw = 0, th = 0, turn = 0, sets = null, data = null;
  const cam = { yaw: 0.9, pitch: 0.2, dist: 50, look: [0, 0, 0] };

  function upload(d) {
    if (sets) for (const s of [sets.dots, sets.lines]) { s.buffers.forEach((b) => gl.deleteBuffer(b)); gl.deleteVertexArray(s.vao); }
    data = d;
    const make = (list) => {
      const vao = gl.createVertexArray(), buffers = []; gl.bindVertexArray(vao);
      for (const [loc, arr, k, type, normal] of list) { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, arr, loc === 4 ? gl.DYNAMIC_DRAW : gl.STATIC_DRAW); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc, k, type, normal, 0, 0); buffers.push(b); }
      return { vao, buffers };
    };
    const F = gl.FLOAT, B = gl.UNSIGNED_BYTE;
    d.show = new Uint8Array(d.n).fill(255); d.lines.show = new Uint8Array(d.lines.n).fill(255);
    sets = { dots: make([[0, d.pos, 3, F, false], [1, d.rgb, 4, B, true], [2, d.size, 1, F, false], [3, d.time, 1, F, false], [4, d.show, 1, B, true], [5, d.spin, 1, F, false]]),
      lines: make([[0, d.lines.pos, 3, F, false], [1, d.lines.rgb, 4, B, true], [2, d.lines.meta, 3, F, false], [4, d.lines.show, 1, B, true], [5, d.lines.spin, 1, F, false]]) };
    gl.bindVertexArray(null);
  }
  function refresh() {
    for (const [s, arr] of [[sets.dots, data.show], [sets.lines, data.lines.show]]) { gl.bindBuffer(gl.ARRAY_BUFFER, s.buffers[4 - (s === sets.lines)]); gl.bufferSubData(gl.ARRAY_BUFFER, 0, arr); }
  }
  function frame() {
    const cp = Math.cos(cam.pitch), f = [-Math.cos(cam.yaw) * cp, -Math.sin(cam.pitch), -Math.sin(cam.yaw) * cp];
    const r = [-Math.sin(cam.yaw), 0, Math.cos(cam.yaw)], u = [r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0]].map((x) => -x);
    const zoom = 1 / Math.tan(0.41), a = canvas.width / canvas.height, lens = a > 1 ? [zoom / a, zoom] : [zoom, zoom * a];
    return { r, u, f, eye: [0, 1, 2].map((i) => cam.look[i] - f[i] * cam.dist), lens };
  }
  /** Where something on an orbit is right now. */
  const where = (p, spin) => { const a = spin * turn, s = Math.sin(a), o = Math.cos(a); return [p[0] * o - p[2] * s, p[1], p[0] * s + p[2] * o]; };
  /** Where a point lands on screen, with the same light bending as the shader. */
  function toScreen(k, x, y, z, out) {
    const dx = x - k.eye[0], dy = y - k.eye[1], dz = z - k.eye[2];
    let a = k.r[0] * dx + k.r[1] * dy + k.r[2] * dz, b = k.u[0] * dx + k.u[1] * dy + k.u[2] * dz; const c = k.f[0] * dx + k.f[1] * dy + k.f[2] * dz;
    if (c < 0.1) return false;
    const e = k.eye, hz = -(k.f[0] * e[0] + k.f[1] * e[1] + k.f[2] * e[2]);
    a /= c; b /= c;
    if (c > hz && hz > 0.5) {
      const hx = -(k.r[0] * e[0] + k.r[1] * e[1] + k.r[2] * e[2]) / hz, hy = -(k.u[0] * e[0] + k.u[1] * e[1] + k.u[2] * e[2]) / hz;
      const m = Math.hypot(a - hx, b - hy) + 1e-5, s = 0.5 * (m + Math.sqrt(m * m + 8 * PULL * (c - hz) / (hz * c))) / m;
      a = hx + (a - hx) * s; b = hy + (b - hy) * s;
    }
    out[0] = (a * k.lens[0] * 0.5 + 0.5) * canvas.clientWidth; out[1] = (0.5 - b * k.lens[1] * 0.5) * canvas.clientHeight; out[2] = c;
    return true;
  }
  /** The dot under the pointer. Same math as toScreen, written out because it runs over millions of dots. */
  function pick(px, py, now, onlyPrompts) {
    if (!data) return -1;
    const k = frame(), end = onlyPrompts ? data.prompts : data.n, { pos, show, time, spin } = data, [ex, ey, ez] = k.eye;
    const [rx, ry, rz] = k.r, [ux, uy, uz] = k.u, [fx, fy, fz] = k.f;
    const hz = -(fx * ex + fy * ey + fz * ez), hx = -(rx * ex + ry * ey + rz * ez) / hz, hy = -(ux * ex + uy * ey + uz * ez) / hz;
    const w = canvas.clientWidth / 2 * k.lens[0], h = canvas.clientHeight / 2 * k.lens[1], tx = (px - canvas.clientWidth / 2) / w, ty = (canvas.clientHeight / 2 - py) / h;
    let best = -1, score = 225, was = NaN, sin = 0, cos = 1;
    for (let i = 0, j = 0; i < end; i++, j += 3) {
      if (show[i] < 90 || time[i] > now) continue;
      if (spin[i] !== was) { was = spin[i]; sin = Math.sin(was * turn); cos = Math.cos(was * turn); }
      const dx = pos[j] * cos - pos[j + 2] * sin - ex, dy = pos[j + 1] - ey, dz = pos[j] * sin + pos[j + 2] * cos - ez, c = fx * dx + fy * dy + fz * dz;
      if (c < 0.1) continue;
      let a = (rx * dx + ry * dy + rz * dz) / c, b = (ux * dx + uy * dy + uz * dz) / c;
      if (c > hz && hz > 0.5) {
        const p = a - hx, q = b - hy, m2 = p * p + q * q + 1e-10, s = 0.5 * (1 + Math.sqrt(1 + 8 * PULL * (c - hz) / (hz * c * m2)));
        a = hx + p * s; b = hy + q * s;
      }
      const u = (a - tx) * w, v = (b - ty) * h, d = u * u + v * v + (i < data.prompts ? 0 : 20);
      if (d < score) { score = d; best = i; }
    }
    return best;
  }
  function draw(time, now, quality = 1, orbit = turn) {
    turn = orbit;
    const ratio = Math.min(devicePixelRatio || 1, 2) * quality, w = Math.round(canvas.clientWidth * ratio), h = Math.round(canvas.clientHeight * ratio);
    if (!w || !h) return;
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    const k = frame();
    const view = new Float32Array([k.r[0], k.u[0], k.f[0], k.r[1], k.u[1], k.f[1], k.r[2], k.u[2], k.f[2]]);
    const camera = (g) => { gl.useProgram(g.p); gl.uniform3fv(g.u.uEye, k.eye); gl.uniformMatrix3fv(g.u.uView, false, view); gl.uniform2fv(g.u.uLens, k.lens); gl.uniform1f(g.u.uTurn, turn); gl.uniform1f(g.u.uUnder, 1); if (g.u.uTime) gl.uniform1f(g.u.uTime, time); if (g.u.uNow) gl.uniform1f(g.u.uNow, now); };
    if (wide && (tw !== w || th !== h)) {
      gl.bindTexture(gl.TEXTURE_2D, tex); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA16F, tw = w, th = h, 0, gl.RGBA, gl.HALF_FLOAT, null);
      for (const n of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, n, gl.NEAREST);
      gl.bindFramebuffer(gl.FRAMEBUFFER, target); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
    }
    gl.bindTexture(gl.TEXTURE_2D, null); gl.bindFramebuffer(gl.FRAMEBUFFER, wide ? target : null);
    gl.viewport(0, 0, w, h); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT);
    if (!data?.n) { if (wide) { gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.clear(gl.COLOR_BUFFER_BIT); } return; }
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE);
    camera(lines); gl.uniform1f(lines.u.uGain, 0.6 * Math.min(1, Math.sqrt(180000 / data.lines.n))); gl.bindVertexArray(sets.lines.vao); gl.drawArrays(gl.LINES, 0, data.lines.n);
    // The more dots there are, the smaller each one gets.
    const crowd = Math.max(0.34, Math.min(1, Math.pow(9000 / data.n, 0.16)));
    const gain = Math.min(1, Math.pow(40000 / data.n, 0.52));
    camera(dots); gl.uniform1f(dots.u.uScale, h * 0.66 * crowd); gl.uniform1f(dots.u.uMin, 1.6 * ratio); gl.uniform1f(dots.u.uGain, gain); gl.uniform1f(dots.u.uFloor, wide ? 0.002 : 0.008); gl.bindVertexArray(sets.dots.vao); gl.drawArrays(gl.POINTS, 0, data.n);
    // Light from behind also reaches us around the underside: the same dots again, fainter.
    gl.uniform1f(dots.u.uUnder, -1); gl.uniform1f(dots.u.uGain, gain * 0.45); gl.drawArrays(gl.POINTS, 0, data.n);
    if (wide) { gl.disable(gl.BLEND); gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.useProgram(tone.p); gl.bindTexture(gl.TEXTURE_2D, tex); gl.bindVertexArray(none); gl.drawArrays(gl.TRIANGLES, 0, 3); }
    gl.bindVertexArray(null);
  }
  return { cam, upload, refresh, draw, pick, where, toScreen: (p, o) => toScreen(frame(), p[0], p[1], p[2], o) };
}
