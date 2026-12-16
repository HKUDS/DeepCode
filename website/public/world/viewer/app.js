/* Castle Ruins — standalone WebGL2 point-cloud viewer. No external libraries. */
"use strict";

const zh = new URLSearchParams(location.search).get("lang")==="zh";
const tr = (en,cn)=>zh?cn:en;
const $ = (id) => document.getElementById(id);
const canvas = $("view");
const loader = $("loader"), barFill = $("bar-fill"), loadMsg = $("load-msg");

function fail(msg) {
  loadMsg.textContent = msg;
  barFill.style.width = "100%";
  barFill.style.background = "#c0574f";
}

/* ---------- tiny mat4 helpers (column-major) ---------- */
function perspective(fovy, aspect, near, far) {
  const f = 1 / Math.tan(fovy / 2), nf = 1 / (near - far);
  return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0]);
}
function lookAt(eye, c, up) {
  let zx = eye[0] - c[0], zy = eye[1] - c[1], zz = eye[2] - c[2];
  let l = Math.hypot(zx, zy, zz); zx /= l; zy /= l; zz /= l;
  let xx = up[1] * zz - up[2] * zy, xy = up[2] * zx - up[0] * zz, xz = up[0] * zy - up[1] * zx;
  l = Math.hypot(xx, xy, xz) || 1; xx /= l; xy /= l; xz /= l;
  const yx = zy * xz - zz * xy, yy = zz * xx - zx * xz, yz = zx * xy - zy * xx;
  return new Float32Array([
    xx, yx, zx, 0, xy, yy, zy, 0, xz, yz, zz, 0,
    -(xx * eye[0] + xy * eye[1] + xz * eye[2]),
    -(yx * eye[0] + yy * eye[1] + yz * eye[2]),
    -(zx * eye[0] + zy * eye[1] + zz * eye[2]), 1,
  ]);
}
const sub3 = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const cross3 = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const norm3 = (a) => { const l = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };

/* ---------- shaders ---------- */
const POINT_VS = `#version 300 es
precision highp float;
in vec3 aPos;      // uint16 quantized
in vec3 aColor;    // uint8 normalized
in vec3 aNormal;   // int8 normalized
uniform mat4 uProj, uView;
uniform vec3 uBBoxMin, uBBoxScale;
uniform float uPointFactor;
out vec3 vColor; out vec3 vNormal; out float vDist;
void main() {
  vec3 p = uBBoxMin + aPos * uBBoxScale;
  vec4 vp = uView * vec4(p, 1.0);
  gl_Position = uProj * vp;
  float d = max(-vp.z, 1e-3);
  gl_PointSize = clamp(uPointFactor / d, 1.0, 48.0);
  vColor = aColor; vNormal = aNormal; vDist = d;
}`;
const POINT_FS = `#version 300 es
precision highp float;
in vec3 vColor; in vec3 vNormal; in float vDist;
uniform float uFogStart, uFogDensity;
out vec4 frag;
void main() {
  vec2 q = gl_PointCoord - 0.5;
  float r = length(q);
  if (r > 0.5) discard;
  float alpha = 1.0 - smoothstep(0.32, 0.50, r);
  vec3 n = normalize(vNormal);
  vec3 sunDir = normalize(vec3(-0.45, 0.78, 0.38));
  vec3 sun = vec3(1.0, 0.94, 0.82);
  vec3 hemi = mix(vec3(0.30, 0.28, 0.25), vec3(0.56, 0.63, 0.76), n.y * 0.5 + 0.5);
  vec3 albedo = pow(vColor, vec3(2.2));
  vec3 lit = albedo * (hemi * 0.62 + sun * max(dot(n, sunDir), 0.0) * 0.95);
  vec3 col = mix(vColor, pow(lit, vec3(1.0 / 2.2)), .24);
  float fog = 1.0 - exp(-max(vDist - uFogStart, 0.0) * uFogDensity);
  col = mix(col, vec3(0.15, 0.17, 0.22), fog * 0.85);
  frag = vec4(col, alpha);
}`;
const LINE_VS = `#version 300 es
precision highp float;
in vec3 aPos;
uniform mat4 uProj, uView;
void main() { gl_Position = uProj * uView * vec4(aPos, 1.0); }`;
const LINE_FS = `#version 300 es
precision highp float;
uniform vec4 uColor;
out vec4 frag;
void main() { frag = uColor; }`;

function compile(gl, type, src) {
  const s = gl.createShader(type);
  gl.shaderSource(s, src); gl.compileShader(s);
  if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
  return s;
}
function program(gl, vs, fs) {
  const p = gl.createProgram();
  gl.attachShader(p, compile(gl, gl.VERTEX_SHADER, vs));
  gl.attachShader(p, compile(gl, gl.FRAGMENT_SHADER, fs));
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  return p;
}

/* ---------- loading ---------- */
async function loadScene() {
  if (location.protocol === "file:") {
    throw new Error("This viewer loads scene.bin over HTTP. Run python3 -m http.server 8000 in the project folder, then open http://localhost:8000/viewer/.");
  }
  const meta = await (await fetch("../export/meta.json")).json();
  const resp = await fetch("../export/scene.bin");
  if (!resp.ok) throw new Error("Could not load ../export/scene.bin — run the pipeline first.");
  const total = +resp.headers.get("content-length") || 0;
  const reader = resp.body.getReader();
  const chunks = []; let got = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value); got += value.length;
    if (total) {
      barFill.style.width = (100 * got / total).toFixed(1) + "%";
      loadMsg.textContent = `Loading scene… ${(got / 1e6).toFixed(1)} / ${(total / 1e6).toFixed(1)} MB`;
    }
  }
  const buf = new Uint8Array(got); let o = 0;
  for (const c of chunks) { buf.set(c, o); o += c.length; }
  return { meta, buf: buf.buffer };
}

/* ---------- main ---------- */
(async function main() {
  let meta, buf;
  try { ({ meta, buf } = await loadScene()); }
  catch (e) { fail(e.message); return; }

  const gl = canvas.getContext("webgl2", { alpha: true, antialias: true });
  if (!gl) { fail("WebGL2 is not available in this browser."); return; }

  const N = meta.num_points, M = meta.num_cameras, off = meta.offsets;
  const bboxMin = meta.bbox_min, bboxScale = meta.bbox_scale;
  const radius = Math.hypot(bboxScale[0] * 65535, bboxScale[1] * 65535, bboxScale[2] * 65535) / 2;

  const pointProg = program(gl, POINT_VS, POINT_FS);
  const lineProg = program(gl, LINE_VS, LINE_FS);
  const U = (p, n) => gl.getUniformLocation(p, n);
  const pu = {
    proj: U(pointProg, "uProj"), view: U(pointProg, "uView"),
    bmin: U(pointProg, "uBBoxMin"), bscale: U(pointProg, "uBBoxScale"),
    factor: U(pointProg, "uPointFactor"), fogStart: U(pointProg, "uFogStart"), fogDensity: U(pointProg, "uFogDensity"),
  };
  const lu = { proj: U(lineProg, "uProj"), view: U(lineProg, "uView"), color: U(lineProg, "uColor") };

  function vbo(data) { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW); return b; }
  const posBuf = vbo(new Uint16Array(buf, off.positions, N * 3));
  const colBuf = vbo(new Uint8Array(buf, off.colors, N * 3));
  const nrmBuf = vbo(new Int8Array(buf, off.normals, N * 3));
  const path = new Float32Array(buf, off.path, M * 3);
  const dirs = new Float32Array(buf, off.path_dirs, M * 3);

  const pointVao = gl.createVertexArray();
  gl.bindVertexArray(pointVao);
  function attr(prog, name, buffer, type, normalized) {
    const loc = gl.getAttribLocation(prog, name);
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 3, type, normalized, 0, 0);
  }
  attr(pointProg, "aPos", posBuf, gl.UNSIGNED_SHORT, false);
  attr(pointProg, "aColor", colBuf, gl.UNSIGNED_BYTE, true);
  attr(pointProg, "aNormal", nrmBuf, gl.BYTE, true);

  // camera path: polyline + a small frustum per camera
  const pathBuf = vbo(path);
  const segs = [];
  const fsize = radius * 0.016;
  for (let i = 0; i < M; i+=10) {
    const c = [path[i * 3], path[i * 3 + 1], path[i * 3 + 2]];
    const f = norm3([dirs[i * 3], dirs[i * 3 + 1], dirs[i * 3 + 2]]);
    const r = norm3(cross3(f, [0, 1, 0])), u = cross3(r, f);
    const ctr = [c[0] + f[0] * fsize, c[1] + f[1] * fsize, c[2] + f[2] * fsize];
    const hw = fsize * 0.62, hh = fsize * 0.36;
    const corners = [[1, 1], [1, -1], [-1, -1], [-1, 1]].map(([a, b]) => [
      ctr[0] + r[0] * a * hw + u[0] * b * hh,
      ctr[1] + r[1] * a * hw + u[1] * b * hh,
      ctr[2] + r[2] * a * hw + u[2] * b * hh,
    ]);
    for (let k = 0; k < 4; k++) {
      segs.push(...c, ...corners[k]);
      segs.push(...corners[k], ...corners[(k + 1) % 4]);
    }
  }
  const frustumBuf = vbo(new Float32Array(segs));
  const pathVao = gl.createVertexArray();
  gl.bindVertexArray(pathVao);
  attr(lineProg, "aPos", pathBuf, gl.FLOAT, false);
  const frustumVao = gl.createVertexArray();
  gl.bindVertexArray(frustumVao);
  attr(lineProg, "aPos", frustumBuf, gl.FLOAT, false);
  gl.bindVertexArray(null);

  /* ---------- camera + controls ---------- */
  const iv = meta.initial_view;
  const fov = iv.fov_deg * Math.PI / 180;
  function stateFrom(eye, target) {
    const d = sub3(eye, target), dist = Math.hypot(...d);
    return { theta: Math.atan2(d[0], d[2]), phi: Math.acos(Math.min(1, Math.max(-1, d[1] / dist))), dist, target: target.slice() };
  }
  const home = stateFrom(iv.eye, iv.target);
  const originalDistance = home.dist;
  function updateHome() {
    home.dist = originalDistance * Math.min(2.15, Math.max(1, innerHeight * 1.45 / Math.max(1,innerWidth)));
  }
  updateHome();
  window.addEventListener("resize", () => {if (innerWidth>0) {updateHome(); reset();}});
  const goal = { theta: home.theta, phi: home.phi, dist: home.dist, target: home.target.slice() };
  const cur = { theta: home.theta, phi: home.phi, dist: home.dist, target: home.target.slice() };
  let showPath = false, splatMul = 1;
  let flying = false, seconds = 0;
  const flight = $("flight");
  function fly(on) {
    flying = on;
    flight.setAttribute("aria-pressed",String(on));
    flight.textContent = on ? tr("Pause","暂停") : tr("Replay flight","航线回放");
  }
  function setPath(on) {
    showPath = on;
    $("btn-path").setAttribute("aria-pressed", String(on));
  }
  flight.onclick = () => {
    if (flying) { fly(false); return; }
    seconds = 0;
    setPath(false);
    fly(true);
  };
  function advance(dt) {
    seconds = Math.min(seconds + dt, 11.93);
    const f = seconds / 11.93 * (M - 1);
    const i = Math.min(M-2, Math.floor(f)), u = f-i;
    const interp = arr => [0,1,2].map(k=>arr[3*i+k]*(1-u)+arr[3*i+k+3]*u);
    const eye = interp(path), dir = norm3(interp(dirs));
    const target = eye.map((v,k)=>v+dir[k]*16);
    Object.assign(goal,stateFrom(eye,target));
    if (seconds >= 11.93) fly(false);
  }
  fly(false);
  if(zh){
    document.documentElement.lang = "zh-CN";
    document.querySelector("#hud-title h1").textContent = "哈尔斯古堡";
    document.querySelector("#hud-title p").textContent = "德国 · 帕绍";
    $("btn-path").textContent = "相机轨迹";
    $("btn-reset").textContent = "复位";
    document.querySelector("#splat-label span").textContent = "点大小";
    document.querySelector("#hud-stats .dim").textContent = "拖动旋转 · 右键平移 · 滚轮缩放";
    document.querySelector("#loader h2").textContent = "加载三维点云";
  }

  const clampDist = (d) => Math.min(radius * 9, Math.max(radius * 0.04, d));
  const clampPhi = (p) => Math.min(Math.PI - 0.03, Math.max(0.03, p));

  function eyeOf(s) {
    const sp = Math.sin(s.phi);
    return [s.target[0] + s.dist * sp * Math.sin(s.theta),
            s.target[1] + s.dist * Math.cos(s.phi),
            s.target[2] + s.dist * sp * Math.cos(s.theta)];
  }
  function pan(dx, dy) {
    const eye = eyeOf(goal), f = norm3(sub3(goal.target, eye));
    const r = norm3(cross3(f, [0, 1, 0])), u = cross3(r, f);
    const k = goal.dist * 0.0016;
    for (let i = 0; i < 3; i++) goal.target[i] += (-dx * r[i] + dy * u[i]) * k;
  }

  const pointers = new Map();
  let pinchDist = 0;
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  canvas.addEventListener("pointerdown", (e) => {
    fly(false);
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY, button: e.button, shift: e.shiftKey });
    canvas.classList.add("dragging");
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinchDist = Math.hypot(a.x - b.x, a.y - b.y);
    }
  });
  canvas.addEventListener("pointermove", (e) => {
    const p = pointers.get(e.pointerId);
    if (!p) return;
    const dx = e.clientX - p.x, dy = e.clientY - p.y;
    p.x = e.clientX; p.y = e.clientY;
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y);
      if (pinchDist > 0) goal.dist = clampDist(goal.dist * pinchDist / Math.max(d, 1));
      pinchDist = d;
      pan(dx * 0.5, dy * 0.5);
      return;
    }
    if (p.button === 2 || p.button === 1 || p.shift) pan(dx, dy);
    else { goal.theta -= dx * 0.0052; goal.phi = clampPhi(goal.phi - dy * 0.0052); }
  });
  const endPointer = (e) => { pointers.delete(e.pointerId); if (!pointers.size) canvas.classList.remove("dragging"); };
  canvas.addEventListener("pointerup", endPointer);
  canvas.addEventListener("pointercancel", endPointer);
  canvas.addEventListener("wheel", (e) => {
    fly(false);
    e.preventDefault();
    goal.dist = clampDist(goal.dist * Math.exp(e.deltaY * 0.0011));
  }, { passive: false });

  function reset() {
    fly(false); setPath(false); $("splat").value=1; splatMul=1;
    Object.assign(goal, { ...home, target: home.target.slice() });
    Object.assign(cur, { ...home, target: home.target.slice() });
  }
  function togglePath() {
    if (showPath) { reset(); return; }
    fly(false); setPath(true);
    Object.assign(goal,{theta:-0.18,phi:0.95,dist:home.dist*1.98,target:[-1,-2,6]});
  }
  $("btn-reset").addEventListener("click", reset);
  $("btn-path").addEventListener("click", togglePath);
  $("splat").addEventListener("input", (e) => { splatMul = +e.target.value; });
  window.addEventListener("keydown", (e) => {
    if (e.key === "r" || e.key === "R") reset();
    if (e.key === "p" || e.key === "P") togglePath();
  });

  /* ---------- stats + credit ---------- */
  $("stat-points").textContent = N.toLocaleString("en-US") + tr(" points"," 个点");
  $("stat-cams").textContent = M + tr(" camera poses"," 个机位");
  $("stat-err").textContent = tr("reprojection ","重投影误差 ") + meta.stats.mean_reprojection_error_px + " px";
  $("credit").textContent = "";
  const link = (url,label) => {
    const anchor=document.createElement("a");
    anchor.href=url; anchor.target="_blank"; anchor.rel="noopener"; anchor.textContent=label;
    $("credit").append(anchor);
  };
  link("https://commons.wikimedia.org/wiki/File:Castle_ruins_in_Germany.webm","Castle ruins in Germany");
  $("credit").append(" · Ingo Zahlheimer · ");
  link("https://creativecommons.org/licenses/by/3.0/","CC BY 3.0");
  $("credit").append(tr(" · Trimmed and reconstructed"," · 剪辑及三维重建"));

  /* ---------- render ---------- */
  gl.enable(gl.DEPTH_TEST);
  gl.enable(gl.SAMPLE_ALPHA_TO_COVERAGE);
  gl.clearColor(0, 0, 0, 0);

  function resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 1.75);
    const w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  }
  window.addEventListener("resize", resize);

  let last = performance.now();
  function frame(now) {
    const dt = Math.min((now - last) / 1000, 0.1); last = now;
    if (flying) advance(dt);
    const k = 1 - Math.exp(-dt * (showPath?4:8));
    cur.theta += (goal.theta - cur.theta) * k;
    cur.phi += (goal.phi - cur.phi) * k;
    cur.dist += (goal.dist - cur.dist) * k;
    for (let i = 0; i < 3; i++) cur.target[i] += (goal.target[i] - cur.target[i]) * k;

    resize();
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    const eye = eyeOf(cur);
    const proj = perspective(fov, canvas.width / canvas.height, cur.dist * 0.02, cur.dist + radius * 14);
    const view = lookAt(eye, cur.target, [0, 1, 0]);

    gl.useProgram(pointProg);
    gl.uniformMatrix4fv(pu.proj, false, proj);
    gl.uniformMatrix4fv(pu.view, false, view);
    gl.uniform3fv(pu.bmin, bboxMin);
    gl.uniform3fv(pu.bscale, bboxScale);
    gl.uniform1f(pu.factor, splatMul * 0.30 * meta.splat_radius * canvas.height / Math.tan(fov / 2));
    gl.uniform1f(pu.fogStart, cur.dist + radius * 0.4);
    gl.uniform1f(pu.fogDensity, 0.35 / radius);
    gl.bindVertexArray(pointVao);
    gl.drawArrays(gl.POINTS, 0, N);

    if (showPath) {
      gl.useProgram(lineProg);
      gl.uniformMatrix4fv(lu.proj, false, proj);
      gl.uniformMatrix4fv(lu.view, false, view);
      gl.uniform4f(lu.color, 1.0, 0.79, 0.38, 1.0);
      gl.bindVertexArray(pathVao);
      gl.drawArrays(gl.LINE_STRIP, 0, M);
      gl.uniform4f(lu.color, 1.0, 0.79, 0.38, 0.92);
      gl.bindVertexArray(frustumVao);
      gl.drawArrays(gl.LINES, 0, segs.length / 3);
    }
    gl.bindVertexArray(null);
    requestAnimationFrame(frame);
  }
  loader.classList.add("hidden");
  requestAnimationFrame(frame);
})().catch((e) => fail("Viewer error: " + e.message));
