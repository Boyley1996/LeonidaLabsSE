// Copyright (C) 2026 Boyley1996 (LeonidaLabsSE, https://github.com/Boyley1996) - GNU GPL v3 with the additional terms in NOTICE.
// Vice City Save Editor: NPC tattoos in 3D. Shows the bare body SixNG exports (vcse-3d/bare/<who>.glb: Mandy's head
// and bare body for Lucia, Jason's for Jason) with the tattoos picked painted onto its skin. Each tattoo is an overlay
// SixNG baked onto the same body (make-npc-tattoo-pictures.py: the skin with only that tattoo, less the bare skin),
// cropped, with where it sits in which part's skin texture layout (vcse-previews/npctattoo/ov-index.json:
// {"<who>__<hash>": [{part, uv, w, h, x, y, cw, ch, file}]}; the parlour's in vcse-previews/tattoo/ov-index.json by
// parlour id, asked for as "p:<id>"). It is drawn on a see-through copy of that part using the
// same UV set. So a tattoo lands exactly where SixNG, and the game, puts it.
// three.js (MIT) from vendor/three.
import * as THREE from 'three';
import {GLTFLoader} from 'three/addons/loaders/GLTFLoader.js';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {MeshoptDecoder} from './vendor/meshoptimizer/meshopt_decoder_reference.js';

const BASE = 'vcse-3d/bare/', OV = 'vcse-previews/', HAIR = 0x7cc8ff;
// NPC tattoos by hash ("<who>__<hash>", npctattoo/), parlour tattoos as "<who>__p:<parlour id>" (tattoo/)
let INDEX = null;
const one = (dir, pre) => fetch(OV + dir + '/ov-index.json', {cache: 'no-cache'}).then(r => r.ok ? r.json() : {}).catch(() => ({}))
  .then(j => Object.fromEntries(Object.entries(j || {}).map(([k, v]) => [pre ? k.replace('__', '__' + pre) : k, v.map(x => ({...x, file: dir + '/' + x.file}))])));
export const index = () => (INDEX ||= Promise.all([one('npctattoo', ''), one('tattoo', 'p:')]).then(([a, b]) => ({...a, ...b})));
const imgCache = new Map();
const loadImg = url => {
  if (!imgCache.has(url)) imgCache.set(url, new Promise(ok => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => ok(null); i.src = url; }));
  return imgCache.get(url);
};

export async function has(who, kit) { const I = await index(); return !!(I[who + '__' + kit] || []).length; }

export function create(host) {
  const W = () => host.clientWidth || 320, H = () => host.clientHeight || 420;
  const r = new THREE.WebGLRenderer({antialias: true, alpha: true});
  r.setPixelRatio(Math.min(2, window.devicePixelRatio || 1)); r.setSize(W(), H());
  r.outputColorSpace = THREE.SRGBColorSpace; r.toneMapping = THREE.ACESFilmicToneMapping; r.toneMappingExposure = 1.1;
  host.appendChild(r.domElement);
  const s = new THREE.Scene();
  s.add(new THREE.HemisphereLight(0xffffff, 0x3a3044, 1.6));
  const key = new THREE.DirectionalLight(0xfff4ea, 1.5); key.position.set(0.5, 1.5, 3); s.add(key);
  const back = new THREE.DirectionalLight(0xdfeaff, 0.9); back.position.set(-0.5, 1.2, -3); s.add(back);
  const cam = new THREE.PerspectiveCamera(28, W() / H(), 0.01, 50);
  const ctl = new OrbitControls(cam, r.domElement); ctl.enablePan = false; ctl.enableDamping = true;
  let who = '', model = null, skins = [], want = {who: '', kits: [], focus: ''}, busy = Promise.resolve(), alive = true;
  const loader = new GLTFLoader(); loader.setMeshoptDecoder(MeshoptDecoder);
  // the clothes the character wears, on the same body (they share its skeleton): [{key, url, tint}], shown or hidden
  const clothes = new Map(); let clothesWant = {list: [], show: false}, clothesRun = Promise.resolve();
  function frame(focusBox) {
    const b = focusBox || new THREE.Box3().setFromObject(model), c = b.getCenter(new THREE.Vector3()), sz = b.getSize(new THREE.Vector3());
    const d = Math.max(sz.y, sz.x * 0.7, 0.25) / 2 / Math.tan(THREE.MathUtils.degToRad(14)) * 1.08;
    const dir = cam.position.clone().sub(ctl.target); dir.y = 0;
    if (dir.lengthSq() < 1e-6) dir.set(0, 0, 1);
    dir.normalize(); ctl.target.copy(c); cam.position.copy(c).addScaledVector(dir, d); cam.updateProjectionMatrix(); ctl.update();
  }
  async function loadBody(w) {
    if (model) { s.remove(model); model = null; skins = []; }
    const g = await new Promise((ok, no) => loader.load(BASE + w + '.glb', ok, undefined, no));
    model = g.scene; s.add(model); model.updateMatrixWorld(true);
    model.traverse(m => {
      // SixNG's bare body holds only a 3-point stand-in for the hair, brows and lashes (it doesn't export strands): hidden,
      // the character's own hair comes from the Save Garage assets instead (hair(url) below)
      if (m.isMesh && /hair|brows|lashes|beard/i.test(m.name) && !/head_/.test(m.name)) m.visible = false;
      if (m.isMesh && /nude|head_/.test(m.name) && !/eyes/.test(m.name)) skins.push({name: m.name, mesh: m, layers: new Map()});
    });
    who = w; cam.position.set(0, 0, 3); frame();
  }
  // a see-through copy of a skin mesh for one UV set and texture size, carrying the tattoos (made when first needed)
  function layer(sk, uv, w, h) {
    const k = uv + ':' + w + 'x' + h;
    let L = sk.layers.get(k);
    if (L) return L;
    const canvas = Object.assign(document.createElement('canvas'), {width: w, height: h});
    const tex = new THREE.CanvasTexture(canvas);
    tex.flipY = false; tex.colorSpace = THREE.SRGBColorSpace; tex.channel = uv; tex.anisotropy = 4;
    const mat = sk.mesh.material.clone();
    Object.assign(mat, {map: tex, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -0.5, polygonOffsetUnits: -1});
    for (const t of ['aoMap', 'lightMap', 'emissiveMap', 'alphaMap']) mat[t] = null;
    mat.needsUpdate = true;
    const src = sk.mesh, m = src.isSkinnedMesh ? new THREE.SkinnedMesh(src.geometry, mat) : new THREE.Mesh(src.geometry, mat);
    if (src.isSkinnedMesh) m.bind(src.skeleton, src.bindMatrix);
    m.position.copy(src.position); m.quaternion.copy(src.quaternion); m.scale.copy(src.scale);
    m.renderOrder = 2; m.frustumCulled = false; src.parent.add(m);
    L = {canvas, tex, mesh: m}; sk.layers.set(k, L);
    return L;
  }
  async function paint(kits) {
    const I = await index(), jobs = new Map();             // layer -> [rec, img]
    for (const k of kits) for (const rec of I[who + '__' + k] || []) {
      const sk = skins.find(x => x.name === rec.part);
      if (!sk) continue;
      const im = await loadImg(OV + rec.file);
      if (!im) continue;
      const L = layer(sk, rec.uv || 0, rec.w, rec.h);
      (jobs.get(L) || jobs.set(L, []).get(L)).push([rec, im]);
    }
    for (const sk of skins) for (const L of sk.layers.values()) {
      const list = jobs.get(L) || [], x = L.canvas.getContext('2d');
      x.clearRect(0, 0, L.canvas.width, L.canvas.height);
      for (const [rec, im] of list) x.drawImage(im, rec.x, rec.y, rec.cw, rec.ch);
      L.mesh.visible = list.length > 0; L.tex.needsUpdate = true;
    }
  }
  const tintOf = rgb => Array.isArray(rgb) ? new THREE.Color().setRGB(rgb[0] / 255, rgb[1] / 255, rgb[2] / 255, THREE.SRGBColorSpace)
    : /^#[0-9a-f]{6}$/i.test(String(rgb || '')) ? new THREE.Color(String(rgb)) : null;
  async function applyClothes() {
    const {list, show} = clothesWant, keep = new Set(list.map(x => x.key));
    for (const [k, o] of clothes) if (!keep.has(k)) { s.remove(o); clothes.delete(k); }
    if (show) for (const x of list) {
      if (clothes.has(x.key)) continue;
      const g = await new Promise(ok => loader.load(x.url, ok, undefined, () => ok(null)));
      if (!g || !alive) continue;
      const o = g.scene, c = tintOf(x.tint);
      if (c) o.traverse(m => { if (m.isMesh) { m.material = [].concat(m.material).map(t => { const n = t.clone(); n.color?.copy(c); return n; }); if (m.material.length === 1) m.material = m.material[0]; } });
      o.traverse(m => { if (m.isMesh) { m.renderOrder = 3; m.frustumCulled = false; } });
      clothes.set(x.key, o); s.add(o);
    }
    for (const o of clothes.values()) o.visible = show;
    return {drawn: show ? list.filter(x => clothes.has(x.key)).length : 0, wanted: list.length};
  }
  // the character's hair: Save Garage's hair strands (lines, in the same space as the bare body), light blue
  let hairObj = null, hairUrl = '', hairWho = '';
  async function applyHair(url, w) {
    if (hairObj && (hairUrl !== url || hairWho !== w)) { s.remove(hairObj); hairObj = null; }
    hairUrl = url; hairWho = w;
    if (!url || hairObj) return !!hairObj;
    const g = await new Promise(ok => loader.load(url, ok, undefined, () => ok(null)));
    if (!g || !alive || hairUrl !== url) return false;
    const line = new THREE.LineBasicMaterial({color: HAIR}), face = new THREE.MeshStandardMaterial({color: HAIR, roughness: 0.55, side: THREE.DoubleSide});
    // brows and lashes come in the same file: small pieces (under 3.5 cm tall) drawn dark, so only the hair is blue
    const dark = new THREE.LineBasicMaterial({color: 0x2a2026}), box = new THREE.Box3(), sz = new THREE.Vector3();
    g.scene.updateMatrixWorld(true);
    g.scene.traverse(m => {
      if (!(m.isLine || m.isLineSegments || m.isMesh || m.isPoints)) return;
      m.frustumCulled = false;
      const small = box.setFromObject(m).getSize(sz).y < 0.035;
      m.material = small ? dark : (m.isLine || m.isLineSegments) ? line : face;
    });
    hairObj = g.scene; hairObj.renderOrder = 2; s.add(hairObj);
    return true;
  }
  async function apply() {
    const w = want.who;
    if (w !== who || !model) await loadBody(w);
    await paint(want.kits);
  }
  const tick = () => { if (!alive) return; ctl.update(); r.render(s, cam); requestAnimationFrame(tick); };
  requestAnimationFrame(tick);
  new ResizeObserver(() => { r.setSize(W(), H()); cam.aspect = W() / H(); cam.updateProjectionMatrix(); }).observe(host);
  return {
    set(w, kits, focus) {
      want = {who: w, kits: [...new Set([...(kits || []), ...(focus ? [focus] : [])])], focus: focus || ''};
      busy = busy.then(apply).catch(e => { host.dataset.failed = String(e && e.message || e); });
      return busy;
    },
    clothes(list, show) {
      clothesWant = {list: (list || []).filter(x => x && x.url), show: !!show};
      clothesRun = clothesRun.then(() => busy).then(applyClothes).catch(() => ({drawn: 0, wanted: 0}));
      return clothesRun;
    },
    hair(url) {
      busy = busy.then(() => applyHair(url || '', want.who)).catch(() => false);
      return busy;
    },
    front() { if (model) { cam.position.set(ctl.target.x, ctl.target.y, ctl.target.z + 3); frame(); } },
    back() { if (model) { cam.position.set(ctl.target.x, ctl.target.y, ctl.target.z - 3); frame(); } },
    // LeonidaLabsSE (0.3.6): jump to a body part: [bottom, top] as parts of the body's height, the left/right share of its
    // width, and the side the camera looks from (front, back, left, right)
    part(name) {
      if (!model) return;
      const P = {head: [.86, 1, .3, .7, 'front'], chest: [.62, .82, .2, .8, 'front'], belly: [.5, .66, .25, .75, 'front'], back: [.5, .84, .2, .8, 'back'],
        armL: [.5, .84, .62, 1, 'left'], armR: [.5, .84, 0, .38, 'right'], legs: [.05, .52, .2, .8, 'front'], feet: [0, .1, .2, .8, 'front'], all: [0, 1, 0, 1, 'front']}[name];
      if (!P) return;
      const b = new THREE.Box3().setFromObject(model), sz = b.getSize(new THREE.Vector3());
      const box = new THREE.Box3(new THREE.Vector3(b.min.x + sz.x * P[2], b.min.y + sz.y * P[0], b.min.z), new THREE.Vector3(b.min.x + sz.x * P[3], b.min.y + sz.y * P[1], b.max.z));
      const c = box.getCenter(new THREE.Vector3()), d = {front: [0, 0, 3], back: [0, 0, -3], left: [3, 0, .6], right: [-3, 0, .6]}[P[4]];
      ctl.target.copy(c); cam.position.set(c.x + d[0], c.y, c.z + d[2]);
      frame(name === 'all' ? null : box);
    },
    dispose() { alive = false; r.dispose(); },
  };
}
