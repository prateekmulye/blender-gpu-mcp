// Usage: node level.mjs FOLDER OUT.json a.glb [b.glb ...]
// Loads versions of a game level with the Khronos validator and three.js, in headless Chromium, and writes what a
// game finds in each: named nodes with their data, what lies under them, clips, triangles, and a picture.
import { readFileSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { join, extname } from 'node:path';
import validator from 'gltf-validator';
import { chromium } from 'playwright';

const [root, output, ...models] = process.argv.slice(2);
const threeDir = join(import.meta.dirname, 'node_modules', 'three');
const types = { '.js': 'text/javascript', '.glb': 'model/gltf-binary' };
const server = createServer((req, res) => {
  const url = decodeURIComponent(req.url.split('?')[0]);
  if (url === '/') { res.writeHead(200, { 'content-type': 'text/html' }); return res.end('<script type="importmap">{"imports":{"three":"/three/build/three.module.js"}}</script><body style="margin:0"></body>'); }
  const file = url.startsWith('/three/') ? join(threeDir, url.slice(7)) : join(root, url.slice(3));
  if (!file.startsWith(root) && !file.startsWith(threeDir)) { res.writeHead(403); return res.end(); }
  try { const b = readFileSync(file); res.writeHead(200, { 'content-type': types[extname(file)] ?? 'application/octet-stream' }); res.end(b); }
  catch { res.writeHead(404); res.end(); }
}).listen(0);
await new Promise((r) => server.once('listening', r));
const browser = await chromium.launch({ args: ['--use-gl=swiftshader', '--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: { width: 960, height: 540 } });
await page.goto(`http://127.0.0.1:${server.address().port}/`);
const all = {};
for (const model of models) {
  const { issues } = await validator.validateBytes(new Uint8Array(readFileSync(join(root, model))));
  all[model] = await page.evaluate(async (model) => {
    const THREE = await import('three');
    const { GLTFLoader } = await import('/three/examples/jsm/loaders/GLTFLoader.js');
    const { scene, animations } = await new GLTFLoader().loadAsync('/a/' + model);
    scene.updateMatrixWorld(true);
    const nodes = {}, meshes = new Set(), solid = [];
    let triangles = 0, drawn = 0, ground;
    scene.traverse((o) => {
      if (o.isMesh) {
        drawn++; meshes.add(o.geometry.uuid);
        triangles += (o.geometry.index ?? o.geometry.attributes.position).count / 3;
      }
      if (/ground$/.test(o.name)) ground = o;
      if (Object.keys(o.userData).some((k) => ['collider', 'spawn', 'trigger'].includes(k))) solid.push(o);
    });
    const ray = new THREE.Raycaster(), down = new THREE.Vector3(0, -1, 0);
    for (const o of solid) {
      const at = o.getWorldPosition(new THREE.Vector3());
      ray.set(new THREE.Vector3(at.x, 100, at.z), down);
      const hit = ray.intersectObject(ground, true)[0];
      nodes[o.name] = { data: o.userData, at: at.toArray(), over_ground: hit ? at.y - hit.point.y : null };
    }
    const moving = animations.filter((clip) => {
      const mixer = new THREE.AnimationMixer(scene), pose = () => { const m = []; scene.traverse((o) => { m.push(...o.quaternion.toArray(), ...o.position.toArray()); }); return m; };
      const a = pose(); mixer.clipAction(clip).play(); mixer.update(clip.duration / 2);
      const b = pose(); mixer.stopAllAction();
      return a.some((v, i) => Math.abs(v - b[i]) > .01);
    }).map((c) => c.name);
    document.body.replaceChildren();
    const r = new THREE.WebGLRenderer({ antialias: true });
    r.setSize(960, 540); r.shadowMap.enabled = true; document.body.append(r.domElement);
    const world = new THREE.Scene(); world.background = new THREE.Color(.62, .76, .9);
    const sun = new THREE.DirectionalLight(0xfff2dd, 3); sun.position.set(-20, 30, 15); sun.castShadow = true;
    Object.assign(sun.shadow.camera, { left: -35, right: 35, top: 35, bottom: -35 }); sun.shadow.mapSize.set(2048, 2048); sun.shadow.bias = -.002;
    scene.traverse((o) => { if (o.userData.trigger) o.visible = false; if (o.isMesh) o.castShadow = o.receiveShadow = true; });
    world.add(scene, sun, new THREE.HemisphereLight(0xcfe4ff, 0x59663c, 1.4));
    const cam = new THREE.PerspectiveCamera(42, 16 / 9, .1, 200); cam.position.set(17, 14, 22); cam.lookAt(0, 0, 0);
    r.render(world, cam);
    return { nodes, moving, triangles, drawn, meshes: meshes.size };
  }, model);
  await page.screenshot({ path: join(root, model.replace(/\.glb$/, '.png')) });
  all[model].errors = issues.numErrors;
  all[model].messages = issues.messages.slice(0, 5);
}
await browser.close(); server.close();
writeFileSync(output, JSON.stringify(all, null, 1));
console.log('LEVEL READ OK');
