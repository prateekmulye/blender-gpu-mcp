// Usage: node check.mjs WORKSPACE models/crate.glb sprites/crate.asset.json
// Validates a GLB with the Khronos validator, parses it with three.js'
// GLTFLoader, and loads the sprite atlas into Phaser 4 in headless Chromium.
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { join, extname, dirname } from 'node:path';
import { createRequire } from 'node:module';
import validator from 'gltf-validator';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';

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
if ((report.info.extensionsRequired ?? []).length) fail('requires extensions: ' + report.info.extensionsRequired);

// 2. three.js GLTFLoader
const ab = glb.buffer.slice(glb.byteOffset, glb.byteOffset + glb.byteLength);
const gltf = await new Promise((res, rej) => new GLTFLoader().parse(ab, '', res, rej));
let meshes = 0; const extras = [];
gltf.scene.traverse((o) => { if (o.isMesh) meshes++; if (o.userData?.collider) extras.push(`${o.name}=${o.userData.collider}`); });
console.log(`three: ${meshes} meshes, ${gltf.animations.length} animation clips, userData colliders [${extras}]`);
if (!meshes) fail('three.js found no meshes');

// 3. Phaser 4 atlas in Chromium
const m = JSON.parse(readFileSync(join(root, spriteManifest), 'utf8'));
const phaserJs = join(import.meta.dirname, 'node_modules', 'phaser', 'dist', 'phaser.min.js');
const types = { '.png': 'image/png', '.json': 'application/json', '.js': 'text/javascript', '.html': 'text/html' };
const server = createServer((req, res) => {
  const url = decodeURIComponent(req.url.split('?')[0]);
  let file;
  if (url === '/') { res.writeHead(200, { 'content-type': 'text/html' }); return res.end('<body></body>'); }
  if (url === '/phaser.js') file = phaserJs; else file = join(root, url.replace(/^\/a\//, ''));
  if (!file.startsWith(root) && file !== phaserJs) { res.writeHead(403); return res.end(); }
  try { const b = readFileSync(file); res.writeHead(200, { 'content-type': types[extname(file)] ?? 'application/octet-stream' }); res.end(b); }
  catch { res.writeHead(404); res.end(); }
}).listen(0);
await new Promise((r) => server.once('listening', r));
const port = server.address().port;
const { chromium } = require('playwright');
const browser = await chromium.launch();
const page = await browser.newPage();
await page.goto(`http://127.0.0.1:${port}/`);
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
