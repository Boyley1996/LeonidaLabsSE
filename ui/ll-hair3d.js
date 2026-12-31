// LeonidaLabsSE 0.5.45: a finished hairstyle in the 3D view. Every strand of the style (its bundles already put together
// by "19 - Make the finished hairstyles.bat", one .llhair file per style) is drawn as a thin ribbon that always faces the
// camera, lit along the strand as hair is, and hangs on the head bone, so it sits on the head and moves with it. The hair
// colour is laid on here, root to tip, so one file does for every colour of the style.
// File: 'LLH1', header length, header (JSON), points (16-bit, strands x points x 3), per strand (width x 2, root uv), (variant, bundle)
import * as THREE from 'three';

export function readHair(buf) {
  const d = new DataView(buf);
  if (d.getUint32(0, false) !== 0x4c4c4831) throw new Error('not a hair file');
  const n = d.getUint32(4, true), h = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 8, n))), S = h.strands, P = h.points;
  let o = 8 + n;
  if (!(S > 0 && S <= 60000 && P > 1 && P <= 32) || buf.byteLength < o + S * P * 6 + S * 16) throw new Error('a hair file with parts missing');
  const pts = new Uint16Array(buf, o, S * P * 3); o += S * P * 6; if ((S * P * 6) % 4) o += 4 - (S * P * 6) % 4;
  return {h, S, P, pts, per: new Float32Array(buf, o, S * 4), vb: new Uint8Array(buf, o + S * 16, S * 2)};
}

// how deep each point lies in the hair (0 on the outside, 1 well inside): the strands counted in small boxes from the point
// outwards, so the inside and the roots come out darker, as in the game
function depth(H) {
  const {S, P, pts, h} = H, N = 30, G = new Float32Array(N * N * N), sz = h.size, mx = Math.max(...sz), cell = mx / N;
  const at = (x, y, z) => (x < 0 || y < 0 || z < 0 || x >= N || y >= N || z >= N ? -1 : (x * N + y) * N + z);
  for (let i = 0; i < S * P; i++) { const k = at((pts[i * 3] / 65535 * sz[0] / cell) | 0, (pts[i * 3 + 1] / 65535 * sz[1] / cell) | 0, (pts[i * 3 + 2] / 65535 * sz[2] / cell) | 0); if (k >= 0) G[k]++; }
  const mean = S * P / Math.max(1, G.reduce((a, v) => a + (v > 0), 0));
  const c = [0, 1, 2].map(k => (0 - h.min[k]) / cell), out = new Float32Array(S * P);
  c[0] += .09 / cell;                                        // the middle of the head, above the head bone (its x points up)
  for (let i = 0; i < S * P; i++) {
    const p = [0, 1, 2].map(k => pts[i * 3 + k] / 65535 * sz[k] / cell); let v = [0, 1, 2].map(k => p[k] - c[k]); const l = Math.hypot(...v) || 1; v = v.map(x => x / l);
    let s = 0; for (let q = 1; q < 6; q++) { const k = at((p[0] + v[0] * q) | 0, (p[1] + v[1] * q) | 0, (p[2] + v[2] * q) | 0); if (k >= 0) s += G[k]; }
    out[i] = Math.min(1, s / (mean * 2.6));
  }
  return out;
}

const VERT = `
attribute vec4 a0, a1, a2, a3; attribute float side; attribute float end;
uniform vec3 hMin, hSize; uniform float P, wide, pix; uniform vec2 res;
varying vec3 vT, vV; varying float vS, vK, vD, vR;
float rnd(float n) { return fract(sin(n * 12.9898) * 43758.5453); }
void main() {
  float id = float(gl_InstanceID), q = mod(id, P), s = floor(id / P);
  if (q > P - 1.5) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
  vec3 p0 = a0.xyz * hSize, p1 = a1.xyz * hSize, p2 = a2.xyz * hSize, p3 = a3.xyz * hSize;
  if (q < 0.5) p0 = p1; if (q > P - 2.5) p3 = p2;
  vec3 pos = hMin + mix(p1, p2, end), tan = normalize(mix(p2 - p0, p3 - p1, end) + 1e-7);
  vec4 mv = modelViewMatrix * vec4(pos, 1.0); vec3 T = normalize((modelViewMatrix * vec4(tan, 0.0)).xyz), V = normalize(-mv.xyz);
  float t = (q + end) / (P - 1.0), w = wide * mix(1.0, 0.45, smoothstep(0.55, 1.0, t));
  float px = -mv.z / (projectionMatrix[1][1] * res.y * 0.5); w = max(w, px * pix);
  mv.xyz += normalize(cross(T, V)) * side * w * 0.5;
  vT = T; vV = V; vS = side; vK = t; vD = mix(a1.w, a2.w, end); vR = rnd(s);
  gl_Position = projectionMatrix * mv;
}`;
const FRAG = `
uniform vec3 root, tip, streak; uniform float share, bright; uniform vec3 L1, L2;
varying vec3 vT, vV; varying float vS, vK, vD, vR;
float spec(vec3 T, vec3 H, float e, float sh) { float d = dot(normalize(T + sh * vV), H); return smoothstep(-1.0, 0.0, d) * pow(sqrt(max(0.0, 1.0 - d * d)), e); }
void main() {
  vec3 T = normalize(vT), V = normalize(vV);
  vec3 col = mix(root, tip, smoothstep(0.05, 0.9, vK)); if (fract(vR * 7.13) < share) col = mix(col, streak, 0.9);
  col *= 0.78 + 0.44 * vR;
  float ao = mix(1.0, 0.22, vD) * mix(0.62, 1.0, smoothstep(0.0, 0.22, vK));
  float d1 = sqrt(max(0.0, 1.0 - pow(dot(T, L1), 2.0))), d2 = sqrt(max(0.0, 1.0 - pow(dot(T, L2), 2.0)));
  vec3 c = col * (0.30 + 0.62 * d1 + 0.28 * d2);
  float s1 = spec(T, normalize(L1 + V), 90.0, 0.06 + 0.10 * (vR - 0.5)), s2 = spec(T, normalize(L1 + V), 18.0, -0.10 + 0.14 * (vR - 0.5));
  c += (vec3(0.055) * s1 + (col * 0.55 + 0.004) * s2);
  c *= ao * (1.0 - 0.25 * vS * vS) * bright;
  gl_FragColor = vec4(c, 1.0);
  #include <tonemapping_fragment>
  #include <colorspace_fragment>
}`;

const lin = c => new THREE.Color(c || '#3a281c');            // a CSS colour into the light's own scale
// colour: {root, tip, streak, share} or one '#rrggbb' (its roots a little darker, as the game's are)
export function hairColour(mat, colour) {
  const c = typeof colour === 'string' || !colour ? {tip: colour || '#3a281c'} : colour, u = mat.uniforms, tip = lin(c.tip || c.root);
  u.tip.value.copy(tip); u.root.value.copy(c.root ? lin(c.root) : tip.clone().multiplyScalar(.7));
  u.streak.value.copy(c.streak ? lin(c.streak) : tip); u.share.value = c.streak ? Math.max(0, Math.min(1, c.share ?? .3)) : 0;
}

export function makeHair(buf, {colour, size, light} = {}) {
  const H = readHair(buf), {h, S, P, pts} = H, D = depth(H), n = S * P;
  const A = new Uint16Array((n + 3) * 4);
  for (let i = 0; i < n; i++) { const o = (i + 1) * 4; A[o] = pts[i * 3]; A[o + 1] = pts[i * 3 + 1]; A[o + 2] = pts[i * 3 + 2]; A[o + 3] = D[i] * 65535; }
  const g = new THREE.InstancedBufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(new Float32Array(12), 3));
  g.setAttribute('side', new THREE.BufferAttribute(new Float32Array([-1, 1, -1, 1]), 1)); g.setAttribute('end', new THREE.BufferAttribute(new Float32Array([0, 0, 1, 1]), 1));
  g.setIndex([0, 1, 2, 2, 1, 3]);
  // four neighbouring points a segment: the same numbers read one, two and three points on
  const mk = off => { const b = new THREE.InstancedBufferAttribute(A.subarray(off * 4, (off + n) * 4), 4, true, 1); return b; };
  g.setAttribute('a0', mk(0)); g.setAttribute('a1', mk(1)); g.setAttribute('a2', mk(2)); g.setAttribute('a3', mk(3));
  g.instanceCount = n;
  g.boundingBox = new THREE.Box3(new THREE.Vector3(...h.min), new THREE.Vector3(h.min[0] + h.size[0], h.min[1] + h.size[1], h.min[2] + h.size[2]));
  g.boundingSphere = g.boundingBox.getBoundingSphere(new THREE.Sphere());
  let w = 0; for (let i = 0; i < S; i++) w += H.per[i * 4]; w /= S;
  const m = new THREE.ShaderMaterial({name: 'll-hair', vertexShader: VERT, fragmentShader: FRAG, side: THREE.DoubleSide, uniforms: {
    hMin: {value: new THREE.Vector3(...h.min)}, hSize: {value: new THREE.Vector3(...h.size)}, P: {value: P}, wide: {value: w / Math.max(.2, h.share || 1) ** .8 * 1.15}, pix: {value: .8},
    res: {value: new THREE.Vector2(size?.[0] || 800, size?.[1] || 800)}, root: {value: new THREE.Color()}, tip: {value: new THREE.Color()}, streak: {value: new THREE.Color()}, share: {value: 0}, bright: {value: 1.5},
    L1: {value: new THREE.Vector3(...(light || [.35, .75, .55])).normalize()}, L2: {value: new THREE.Vector3(-.6, .3, -.5).normalize()}}});
  hairColour(m, colour);
  const o = new THREE.Mesh(g, m); o.name = 'll-hair:' + (h.style || ''); o.userData.llHair = h; o.onBeforeRender = r => { r.getDrawingBufferSize(m.uniforms.res.value); };
  return o;
}
