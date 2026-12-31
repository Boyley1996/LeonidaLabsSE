// Copyright (C) 2026 Boyley1996 (LeonidaLabsSE, https://github.com/Boyley1996) - GNU GPL v3 with the additional terms in NOTICE.
// LeonidaLabsSE (Alpha 0.4.0): tattoos painted on the main 3D view's body (viewer3d.js), in place of the tattoo menu's own
// viewer (tattoo3d.js, no longer opened). Each tattoo is an overlay SixNG baked onto the same body pieces our own bodies
// are made of (vcse-previews/npctattoo/ov-index.json and vcse-previews/tattoo/ov-index.json: {"<who>__<hash or p:id>":
// [{part, uv, w, h, x, y, cw, ch, file}]}), drawn on a see-through copy of that body piece using the same UV set, so a
// tattoo lands exactly where the game puts it. The copy shares the piece's geometry and skeleton, so it bends with the
// body sliders and poses, and the triangles the viewer hides under clothes are hidden on it too. three.js (MIT).
import * as THREE from 'three';

const OV = 'vcse-previews/';
let INDEX = null;
const one = (dir, pre) => fetch(OV + dir + '/ov-index.json', {cache: 'no-cache'}).then(r => (r.ok ? r.json() : {})).catch(() => ({}))
  .then(j => Object.fromEntries(Object.entries(j || {}).map(([k, v]) => [pre ? k.replace('__', '__' + pre) : k, (v || []).map(x => ({...x, file: dir + '/' + x.file}))])));
export const index = () => (INDEX ||= Promise.all([one('npctattoo', ''), one('tattoo', 'p:')]).then(([a, b]) => ({...a, ...b})));
const imgs = new Map();
const img = url => {
  if (!imgs.has(url)) imgs.set(url, new Promise(ok => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => ok(null); i.src = url; }));
  return imgs.get(url);
};
const STATE = new WeakMap();                            // body root -> {layers: Map(key -> layer), key: the kits drawn}

function skinMeshes(root) {
  const out = [];
  root.traverse(o => { if (o.isMesh && !o.userData.llTattoo && /nude|head_/.test(o.name) && !/eyes/.test(o.name)) out.push(o); });
  return out;
}
// the name a tattoo record gives its body piece, as three.js names the mesh ("hand_fr1_000_nude_cullgeom00_0")
const same = (mesh, part) => mesh.name === part || mesh.name.replace(/[^a-z0-9_]/gi, '') === String(part).replace(/[^a-z0-9_]/gi, '');
function layer(st, src, uv, w, h) {
  const k = src.uuid + ':' + uv + ':' + w + 'x' + h;
  let L = st.layers.get(k);
  if (L) return L;
  const canvas = Object.assign(document.createElement('canvas'), {width: w, height: h});
  const tex = new THREE.CanvasTexture(canvas);
  tex.flipY = false; tex.colorSpace = THREE.SRGBColorSpace; tex.channel = uv; tex.anisotropy = 4;
  const s0 = [].concat(src.material)[0], mat = s0.clone();
  // 0.66: always just in front of its own skin. The leg skin is pushed back (4/12) for the clothes and the
  // layer sat at 3/9 in front of it, but the upper body's skin (hand_..._nude_cull: chest, belly, back, arms) isn't pushed
  // back, so at 3/9 its tattoos were drawn behind it and never showed
  const back = s0.polygonOffset || s0.userData?.llBack;
  Object.assign(mat, {map: tex, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: back ? 3 : -1, polygonOffsetUnits: back ? 9 : -2});
  for (const t of ['aoMap', 'lightMap', 'emissiveMap', 'alphaMap', 'normalMap', 'roughnessMap', 'metalnessMap']) mat[t] = null;
  // 0.68: the ink's own colour, not tinted or glossed by the skin's material (it looked washed out)
  if (mat.color) mat.color.set(0xffffff); if ('roughness' in mat) mat.roughness = 0.75; if ('metalness' in mat) mat.metalness = 0;
  for (const k of ['sheen', 'clearcoat', 'specularIntensity', 'transmission']) if (k in mat) mat[k] = 0;
  mat.needsUpdate = true;
  const m = src.isSkinnedMesh ? new THREE.SkinnedMesh(src.geometry, mat) : new THREE.Mesh(src.geometry, mat);
  if (src.isSkinnedMesh) m.bind(src.skeleton, src.bindMatrix);
  m.position.copy(src.position); m.quaternion.copy(src.quaternion); m.scale.copy(src.scale);
  m.name = src.name + ' tattoos'; m.renderOrder = 2; m.frustumCulled = false;
  // the viewer's cull treats it as the body piece it copies (same layer, same hidden triangles)
  m.userData = {llTattoo: true, sgLayer: src.userData.sgLayer};
  src.parent.add(m);
  L = {canvas, tex, mesh: m, src};
  st.layers.set(k, L);
  return L;
}
// kits: tattoo keys as the index has them (an NPC tattoo's hash, a parlour tattoo as "p:<id>"). Returns how many were drawn.
export async function paint(root, who, kits) {
  if (!root) return 0;
  const key = who + '|' + [...new Set(kits || [])].sort().join(',');
  let st = STATE.get(root);
  if (!st) STATE.set(root, st = {layers: new Map(), key: ''});
  if (st.key === key) return -1;                         // nothing changed
  st.key = key;
  const I = await index(), skins = skinMeshes(root), jobs = new Map();
  let drawn = 0;
  for (const k of new Set(kits || [])) {
    let any = false;
    for (const rec of I[who + '__' + k] || []) {
      // 0.68: a face or neck tattoo made on our own head goes on any head of the same body (an NPC's face, NPC swap):
      // the heads share their UV layout (checked on 10 NPC heads, 30 Dec 2026)
      const bodyOf = n => (String(n).match(/_([fm]r1)_/) || [])[1];
      const src = skins.find(m => same(m, rec.part)) || (/_head_|^head_/.test(rec.part)
        ? skins.find(m => /_head_|^head_/.test(m.name) && !/eyes/.test(m.name) && bodyOf(m.name) === bodyOf(rec.part)) : null);
      if (!src) continue;
      const im = await img(OV + rec.file);
      if (!im) continue;
      const L = layer(st, src, rec.uv || 0, rec.w, rec.h);
      (jobs.get(L) || jobs.set(L, []).get(L)).push([rec, im]);
      any = true;
    }
    if (any) drawn++;
  }
  if (st.key !== key) return drawn;                      // asked again meanwhile: that call draws
  for (const L of st.layers.values()) {
    const list = jobs.get(L) || [], x = L.canvas.getContext('2d');
    x.clearRect(0, 0, L.canvas.width, L.canvas.height);
    // 0.68 (owner: "less faded, a deeper richer colour"): richer, darker ink, and a second, lighter pass that fills in the
    // soft, half see-through edges, so a tattoo reads clearly on the skin
    x.filter = 'saturate(1.5) contrast(1.35) brightness(0.75)';
    for (const [rec, im] of list) { x.drawImage(im, rec.x, rec.y, rec.cw, rec.ch); x.drawImage(im, rec.x, rec.y, rec.cw, rec.ch); }
    x.filter = 'none';
    L.mesh.visible = list.length > 0 && L.src.visible !== false; L.tex.needsUpdate = true;
  }
  return drawn;
}
// which tattoos the index has for this character (for "can show in 3D" marks)
export async function has(who, k) { const I = await index(); return !!(I[who + '__' + k] || []).length; }
