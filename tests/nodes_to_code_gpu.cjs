// Runs Nodes to Code modules that hold code nodes in headless Chromium (they need WebGL2) and
// compares them with what Blender made. Called by test_nodes_to_code.py:
//   node tests/nodes_to_code_gpu.cjs <folder> <case>...
// Each <case>.js is a module, <case>.json Blender's positions, color and value. Prints JSON.
const fs = require('fs'), path = require('path');
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) {
  console.log(JSON.stringify({ skipped: 'Playwright is not installed, so code nodes were not run in a browser' }));
  process.exit(0);
}
const [folder, ...cases] = process.argv.slice(2);

const page = `<!doctype html><script type="module">
import * as cn from './codenodes_three.js';
const out = [];
const far = (a, b) => { let e = 0; for (let i = 0; i < a.length; i++) e = Math.max(e, Math.abs(a[i] - b[i])); return e; };
for (const name of ${JSON.stringify(cases)}) {
  try {
    const mod = (await import('./' + name + '.js')).default, ref = await (await fetch('./' + name + '.json')).json();
    const mesh = mod.build().mesh;
    const pos = far(mesh.positions, ref.positions), sameCount = mesh.nVerts * 3 === ref.positions.length;
    const color = ref.color ? far(mesh.attrs.get('color').data, ref.color) : 0;
    const value = ref.value ? far(mesh.attrs.get('value').data, ref.value) : 0;
    out.push({ name: name + ' build()', ok: sameCount && pos < 2e-3 && color < 2e-3 && value < 2e-3,
               note: 'matches Blender: ' + mesh.nVerts + ' vertices, positions within ' + pos.toExponential(1) +
                     ', color ' + color.toExponential(1) + ', value ' + value.toExponential(1) });
    const gl = document.createElement('canvas').getContext('webgl2');
    const later = { time: 3.25 }, moved = mod.build({}, later).mesh.positions;
    const g0 = cn.evaluateOnGpu(gl, mod, {}), g1 = cn.evaluateOnGpu(gl, mod, {}, later);
    const e0 = far(g0, mesh.positions), e1 = far(g1, moved), dt = far(moved, mesh.positions);
    out.push({ name: name + ' GPU form', ok: e0 < 1e-4 && e1 < 1e-4 && dt > 1e-3,
               note: 'the vertex shader agrees with build() (' + e0.toExponential(1) + ', and ' + e1.toExponential(1) +
                     ' at another time, which moves it ' + dt.toFixed(3) + ')' });
  } catch (err) { out.push({ name, ok: false, note: String(err && err.stack || err).slice(0, 600) }); }
}
window.done = { cases: out };
</script>`;

(async () => {
  const types = { '.js': 'text/javascript', '.json': 'application/json', '.html': 'text/html' };
  const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  try {
    const tab = await browser.newPage();
    await tab.route('http://cn.test/**', (route) => {
      const url = new URL(route.request().url());
      if (url.pathname === '/check.html') return route.fulfill({ body: page, contentType: 'text/html' });
      const file = path.join(folder, decodeURIComponent(url.pathname));
      if (!fs.existsSync(file)) return route.fulfill({ status: 404, body: 'missing' });
      route.fulfill({ body: fs.readFileSync(file), contentType: types[path.extname(file)] || 'text/plain' });
    });
    await tab.goto('http://cn.test/check.html');
    await tab.waitForFunction(() => window.done !== undefined, null, { timeout: 300000 });
    console.log(JSON.stringify(await tab.evaluate(() => window.done)));
  } finally { await browser.close(); }
})().catch((err) => { console.error(err); process.exit(1); });
