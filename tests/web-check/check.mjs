// Usage: node check.mjs WORKSPACE models/crate.glb sprites/crate.asset.json
// Validates a GLB with the Khronos validator, parses it with three.js'
// GLTFLoader, and loads the sprite atlas into Phaser 4 in headless Chromium.
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { join, extname, dirname } from 'node:path';
import { createRequire } from 'node:module';
import validator from 'gltf-validator';

const [root, model, spriteManifest] = process.argv.slice(2);
const require = createRequire(import.meta.url);
let failed = false;
const fail = (m) => { console.error('FAIL', m); failed = true; };

// 1. Khronos glTF validator
const glb = readFileSync(join(root, model));
const report = await validator.validateBytes(new Uint8Array(glb));
const { numErrors, numWarnings } = report.issues;
console.log(`validator: ${numErrors} errors, ${numWarnings} warnings, extensions used: ${report.info.extensionsUsed ?? []}, required: ${report.info.extensionsRequired ?? []}`);
if (numErrors) fail(JSON.stringify(report.issues.messages.slice(0, 5)));
for (const msg of report.issues.messages.filter((x) => x.severity === 1).slice(0, 5)) console.log(`  warning ${msg.code}: ${msg.message} (${msg.pointer ?? ''})`);
if ((report.info.extensionsRequired ?? []).length) fail('requires extensions: ' + report.info.extensionsRequired);

// 2 and 3: three.js GLTFLoader and a Phaser 4 atlas, both in headless Chromium,
// so textures decode the way they would in a real game.
const m = JSON.parse(readFileSync(join(root, spriteManifest), 'utf8'));
const phaserJs = join(import.meta.dirname, 'node_modules', 'phaser', 'dist', 'phaser.min.js');
const threeDir = join(import.meta.dirname, 'node_modules', 'three');
const types = { '.png': 'image/png', '.json': 'application/json', '.js': 'text/javascript', '.html': 'text/html', '.glb': 'model/gltf-binary' };
const server = createServer((req, res) => {
  const url = decodeURIComponent(req.url.split('?')[0]);
  let file;
  if (url === '/') { res.writeHead(200, { 'content-type': 'text/html' }); return res.end('<script type="importmap">{"imports":{"three":"/three/build/three.module.js"}}</script><body></body>'); }
  if (url === '/phaser.js') file = phaserJs;
  else if (url.startsWith('/three/')) file = join(threeDir, url.slice('/three/'.length));
  else file = join(root, url.replace(/^\/a\//, ''));
  if (!file.startsWith(root) && !file.startsWith(threeDir) && file !== phaserJs) { res.writeHead(403); return res.end(); }
  try { const b = readFileSync(file); res.writeHead(200, { 'content-type': types[extname(file)] ?? 'application/octet-stream' }); res.end(b); }
  catch { res.writeHead(404); res.end(); }
}).listen(0);
await new Promise((r) => server.once('listening', r));
const port = server.address().port;
const { chromium } = require('playwright');
const browser = await chromium.launch();
const page = await browser.newPage();
await page.goto(`http://127.0.0.1:${port}/`);
const t3 = await page.evaluate(async (model) => {
  const { GLTFLoader } = await import('/three/examples/jsm/loaders/GLTFLoader.js');
  const gltf = await new GLTFLoader().loadAsync('/a/' + model);
  const THREE = await import('three');
  let meshes = 0, normalMaps = 0, maps = 0, skinned = 0, morphs = 0, uvs = 0; const extras = []; const bones = [];
  gltf.scene.traverse((o) => {
    if (o.isBone) bones.push(o);
    if (o.isMesh) {
      meshes++;
      if (o.isSkinnedMesh) skinned++;
      if (o.geometry?.attributes?.uv) uvs++;
      morphs += Object.keys(o.morphTargetDictionary ?? {}).length;
      for (const mat of [].concat(o.material)) {
        if (mat.normalMap?.image?.width) normalMaps++;
        if (mat.map?.image?.width) maps++;
      }
    }
    if (o.userData?.collider) extras.push(`${o.name}=${o.userData.collider}`);
  });
  // Play every clip a little way in and check that something actually moves.
  const moving = [];
  for (const clip of gltf.animations) {
    const mixer = new THREE.AnimationMixer(gltf.scene);
    const nodes = []; gltf.scene.traverse((o) => nodes.push(o));
    const pose = () => nodes.map((o) => [o.position.clone(), o.quaternion.clone(), o.scale.clone(), [...(o.morphTargetInfluences ?? [])]]);
    const before = pose();
    const action = mixer.clipAction(clip); action.play(); mixer.update(clip.duration * 0.45);
    const moved = pose().some(([p, q, sc, mt], i) => p.distanceTo(before[i][0]) > 1e-3 || q.angleTo(before[i][1]) > 0.02
      || sc.distanceTo(before[i][2]) > 1e-3 || mt.some((v, j) => Math.abs(v - (before[i][3][j] ?? 0)) > 0.02));
    if (moved) moving.push(clip.name);
    action.stop(); mixer.uncacheRoot(gltf.scene);
  }
  return { meshes, uvs, normalMaps, maps, clips: gltf.animations.length, clipNames: gltf.animations.map((c) => c.name), moving, skinned, morphs, bones: bones.length, extras };
}, model);
console.log(`three: ${t3.meshes} meshes (${t3.uvs} with UVs, ${t3.skinned} skinned, ${t3.bones} bones, ${t3.morphs} morph targets), ${t3.clips} animation clips [${t3.clipNames}] of which moving [${t3.moving}], ${t3.normalMaps} normal maps and ${t3.maps} color maps decoded, userData colliders [${t3.extras}]`);
if (t3.clips && t3.moving.length !== t3.clips) fail('an animation clip does not move anything');
if (!t3.meshes) fail('three.js found no meshes');
await page.addScriptTag({ url: '/phaser.js' });
const out = await page.evaluate(async (m) => new Promise((resolve) => {
  const id = m.id;
  new Phaser.Game({ type: Phaser.CANVAS, width: 64, height: 64, banner: false, audio: { noAudio: true },
    scene: { preload() { this.load.atlas(id, '/a/' + m.files.image.path, '/a/' + m.files.phaser_atlas.path); },
      create() {
        const tex = this.textures.get(id);
        const made = [];
        for (const [key, a] of Object.entries(m.sprite.animations)) {
          const anim = this.anims.create({ key, frames: a.frames.map((f) => ({ key: id, frame: f })), frameRate: 12, repeat: -1 });
          made.push(`${key}:${anim.frames.length}`);
        }
        this.add.sprite(32, 32, id).play(Object.keys(m.sprite.animations)[0]);
        resolve({ frames: tex.getFrameNames().length, missing: tex.key === '__MISSING', anims: made });
      } } });
}), m);
await browser.close(); server.close();
console.log(`phaser: ${out.frames} frames, animations ${out.anims.join(' ')}`);
if (out.missing || !out.frames) fail('Phaser could not load the atlas');
if (out.anims.some((a) => a.endsWith(':0'))) fail('an animation has no frames');
console.log(failed ? 'WEB CHECK FAIL' : 'WEB CHECK PASS');
process.exit(failed ? 1 : 0);
