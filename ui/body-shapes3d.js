// LeonidaLabsSE (0.5.45): the game's own body slider shapes on the 3D body.
// Data: vcse-3d/body-shapes.json, made by SixNG from the game (bat 18): for each body and each game slider, at each
// amount exported, how every bone moved from the neutral body (a position change, a turn and a size change).
// A slider between two amounts is a straight blend of the two; at 0 nothing moves. Several sliders add up: positions
// and sizes are added, turns are multiplied (checked against the game's own mixed-slider exports, positions to 1e-7).
// Pure maths, no three.js: the caller hands in each bone's rest pose and gets back absolute bone poses for setPose.
const NAMES = (() => {
  const P = {'back': 'back', 'belly': 'belly', 'butt': 'butt', 'calf': 'calf', 'chest': 'chest', 'forearm': 'forearm', 'hip': 'hip',
    'neck': 'neck', 'obliques': 'muffin', 'shoulder': 'shoulder', 'thigh': 'thigh', 'upper arm': 'upperarm', 'biceps': 'biceps', 'triceps': 'triceps'};
  const m = {};
  for (const [l, g] of Object.entries(P)) { if (g !== 'biceps' && g !== 'triceps') m['Weight: ' + l] = 'gcweight' + g; m['Muscle: ' + l] = 'gcmuscle' + g; }
  Object.assign(m, {'Breasts: plastic': 'gcplasticbreasts', 'Breasts: spacing': 'gcbreastspacing', 'Belly: roundness': 'gcbellyround', 'Butt: shape': 'gcbutt',
    'Chest: height': 'gcchestheight', 'Chest: lift': 'gcbreastheight', 'Chest: volume': 'gcbreasts', 'Hip: height': 'gchipheight', 'Thigh: upper width': 'gchipwidth'});
  return m;
})();
export const GAME_SLIDER = NAMES;

let DATA = null, LOADING = null;
export function bodyShapesReady(who) { return !!DATA?.who?.[who]; }
export function loadBodyShapes(base = '') {
  if (DATA) return Promise.resolve(DATA);
  return LOADING ||= fetch(base + 'vcse-3d/body-shapes.json', {credentials: 'omit', cache: 'no-cache'}).then(r => { if (!r.ok) throw new Error('shapes'); return r.json(); })
    .then(j => (DATA = j)).catch(() => { LOADING = null; return null; });
}
export function setBodyShapes(j) { DATA = j; }                     // for tests

const qmul = (a, b) => [a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1], a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0],
  a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3], a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]];
const IDQ = [0, 0, 0, 1];

// one slider's change at amount v: {bone: [dt x3, dq x4, ds x3]}, blended between the exported amounts (0 = no change)
function at(table, v) {
  if (!v) return null;
  const sg = v > 0 ? 1 : -1, ks = Object.keys(table).map(Number).filter(k => k * sg > 0).map(Math.abs).sort((a, b) => a - b);
  if (!ks.length) return null;                                    // an amount this slider has no shape for
  const want = Math.min(Math.abs(v), ks[ks.length - 1]);
  let lo = 0, hi = ks[0];
  for (const k of ks) { if (want <= k + 1e-9) { hi = k; break; } lo = k; hi = k; }
  const key = a => table[String(a * sg)] || {}, A = lo ? key(lo) : {}, B = key(hi), f = hi === lo ? 1 : (want - lo) / (hi - lo), out = {};
  const ID = [0, 0, 0, 0, 0, 0, 1, 0, 0, 0];
  for (const b of new Set([...Object.keys(A), ...Object.keys(B)])) {
    const x = A[b] || ID, y = B[b] || ID, r = new Array(10);
    for (let i = 0; i < 10; i++) r[i] = x[i] + (y[i] - x[i]) * f;
    const n = Math.hypot(r[3], r[4], r[5], r[6]) || 1; for (let i = 3; i < 7; i++) r[i] /= n;
    out[b] = r;
  }
  return out;
}

// regions: {'Weight: belly': 0.8, ...} (the app's slider names). rest(name) -> {t:[x,y,z], r:[x,y,z,w], s:[x,y,z]} or null.
// Returns {bones: {name: {t, r, s}}} for the bones that move, or null if this body has no data.
export function exactBodyPose(who, regions, rest) {
  const W = DATA?.who?.[who]; if (!W) return null;
  const sum = {};
  for (const [label, v] of Object.entries(regions || {})) {
    const g = NAMES[label], tab = g && W.shapes[g];
    if (!tab || !Number.isFinite(v)) continue;
    const d = at(tab, v); if (!d) continue;
    for (const [b, x] of Object.entries(d)) {
      const s = sum[b] ||= {t: [0, 0, 0], q: IDQ, s: [0, 0, 0]};
      for (let i = 0; i < 3; i++) { s.t[i] += x[i]; s.s[i] += x[7 + i]; }
      s.q = qmul(s.q, [x[3], x[4], x[5], x[6]]);
    }
  }
  const bones = {};
  for (const [b, s] of Object.entries(sum)) {
    const r = rest(b), n = W.neutral[b]; const base = r || (n ? {t: n.slice(0, 3), r: n.slice(3, 7), s: n.slice(7, 10)} : null);
    if (!base) continue;
    const q = qmul(base.r, s.q), L = Math.hypot(...q) || 1;
    bones[b] = {t: base.t.map((v, i) => v + s.t[i]), r: q.map(v => v / L), s: base.s.map((v, i) => v * (1 + s.s[i]))};
  }
  return {bones};
}

// LeonidaLabsSE 0.5.64: clothes follow the body sliders exactly. The game's clothes carry their own fitting bones (GM_*,
// MH_*, ...) that the game's body-shape rig moves with every slider; SixNG exported how each piece's fitting bones move
// at every slider amount (bat 22b, 1,565 pieces). Data: vcse-3d/fit/<body>.json: jobs ("gcweighthip@1"), tracks (one
// bone's moves over the jobs, shared by pieces with the same rig: [job, dt x3, dq x4, ds x3] in 1e-5 units) and pieces
// ({piece: {bone: track}}). Blended and added up exactly as the body's own shapes.
const FIT = {}, FITL = {}, FITC = new Map();
export function loadFit(base = '', who) {
  if (!who || FIT[who]) return Promise.resolve(FIT[who] || null);
  return FITL[who] ||= fetch(base + 'vcse-3d/fit/' + who + '.json', {credentials: 'omit', cache: 'no-cache'}).then(r => { if (!r.ok) throw new Error('fit'); return r.json(); })
    .then(j => { const keys = Object.keys(j.pieces || {}).sort((a, b) => b.length - a.length); return (FIT[who] = {...j, keys}); }).catch(() => { FITL[who] = null; return null; });
}
export function setFit(who, j) { FIT[who] = {...j, keys: Object.keys(j.pieces || {}).sort((a, b) => b.length - a.length)}; }   // for tests
// the piece a mesh belongs to (three.js names it "<piece>geom00_0" or "<piece>_geom00_0")
export function fitPiece(who, name) {
  const F = FIT[who]; if (!F || !name) return null;
  const n = String(name).replace(/[^a-z0-9_]/gi, '');
  return F.keys.find(k => n.startsWith(k)) || null;
}
function fitTables(who, piece) {
  const F = FIT[who], P = F?.pieces?.[piece]; if (!P) return null;
  const ck = who + '|' + piece; if (FITC.has(ck)) return FITC.get(ck);
  const sc = F.scale || 1e-5, T = {};
  for (const [bone, ti] of Object.entries(P)) for (const row of F.tracks[ti] || []) {
    const [g, a] = F.jobs[row[0]].split('@'), x = row.slice(1).map(v => v * sc);
    ((T[g] ||= {})[a] ||= {})[bone] = x;
  }
  FITC.set(ck, T);
  return T;
}
// regions as exactBodyPose takes them. Returns {bone: {t: [dx,dy,dz], q: [x,y,z,w], s: [sx,sy,sz] (relative)}} or null
export function fitDelta(who, piece, regions) {
  const T = piece && fitTables(who, piece); if (!T) return null;
  const sum = {};
  for (const [label, v] of Object.entries(regions || {})) {
    const g = NAMES[label], tab = g && T[g];
    if (!tab || !Number.isFinite(v)) continue;
    const d = at(tab, v); if (!d) continue;
    for (const [b, x] of Object.entries(d)) {
      const s = sum[b] ||= {t: [0, 0, 0], q: IDQ, s: [0, 0, 0]};
      for (let i = 0; i < 3; i++) { s.t[i] += x[i]; s.s[i] += x[7 + i]; }
      s.q = qmul(s.q, [x[3], x[4], x[5], x[6]]);
    }
  }
  return Object.keys(sum).length ? sum : null;
}
