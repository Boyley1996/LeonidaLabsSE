// LeonidaLabsSE 0.73-4 - Copyright (C) 2026 Boyley1996 - GNU GPL v3 (see LICENSE and NOTICE). Built on Save Garage by NotHGM.
// The eye colour picked on the Eye colour page, shown on the 3D model: the eye model's colour texture is swapped for the
// picked colour's (ui/ll-eyes/tex/<texture>.webp, from the game's eye textures, bat 50c). null puts the model's own back.
// Only the eye pieces' colour map changes; nothing else of the model or its materials is touched.
import * as THREE from 'three';
const cache = new Map(), loader = new THREE.TextureLoader();
function tex(url) {
  if (!cache.has(url)) cache.set(url, loader.loadAsync(url).then(t => { t.colorSpace = THREE.SRGBColorSpace; t.flipY = false; t.anisotropy = 4; return t; }, () => null));
  return cache.get(url);
}
// three.js drops the '/' from glTF names (…_eyes/geom00_0 becomes …_eyesgeom00_0); the material keeps its name
const EYE = /_eyes(_full)?(\/|geom|shader|$)/i;
const isEye = o => o.isMesh && (EYE.test(o.name || '') || [].concat(o.material).some(m => EYE.test(m?.name || '')));
// -> how many eye pieces were changed (0 when the model has none)
export async function paint(root, url) {
  if (!root) return 0;
  const t = url ? await tex(url) : null;
  let n = 0;
  root.traverse(o => {
    if (!isEye(o)) return;
    for (const m of [].concat(o.material)) {
      if (!m) continue;
      if (!('llEyeMap0' in m.userData)) m.userData.llEyeMap0 = m.map || null;
      const want = t || m.userData.llEyeMap0;
      if (m.map !== want) { m.map = want; m.needsUpdate = true; }
      n++;
    }
  });
  return n;
}
