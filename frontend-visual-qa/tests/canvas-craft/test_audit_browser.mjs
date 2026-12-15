import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const exec = promisify(execFile);
const cli = fileURLToPath(new URL('../../scripts/canvas_craft_audit.mjs', import.meta.url));
const contract = fileURLToPath(new URL('../../assets/canvas-craft.example.json', import.meta.url));

async function audit(t, fixture, fault, override = contract) {
  const out = await mkdtemp(path.join(tmpdir(), 'canvas-craft-test-'));
  t.after(() => rm(out, { recursive: true, force: true }));
  if (typeof override !== 'string') {
    const candidate = override;
    override = path.join(out, 'craft.json');
    await writeFile(override, JSON.stringify(candidate));
  }
  const target = fixture instanceof URL ? fixture : new URL(`./fixtures/${fixture}.html`, import.meta.url);
  if (fault) target.searchParams.set('fail', fault);
  let exitCode = 0;
  let output;
  try {
    output = await exec(process.execPath, [cli, '--target', target.href, '--contract', override, '--out', out],
      { timeout: 45000 });
  } catch (error) {
    if (typeof error.code !== 'number') throw error;
    exitCode = error.code;
    output = error;
  }
  const results = JSON.parse(await readFile(path.join(out, 'audit_results.json'), 'utf8'));
  const summary = JSON.parse(output.stdout);
  t.diagnostic(JSON.stringify(summary));
  assert.equal(results.exitCode, exitCode);
  return { exitCode, results, out };
}

const fixtureContract = async () => JSON.parse(await readFile(contract, 'utf8'));

test('stationary-only contracts report a focused pass and a focused regression', async t => {
  const { version, viewport, camera, stationaryActions, explicitCameraActions, fitAction } = await fixtureContract();
  const focused = { version, viewport, camera, stationaryActions, explicitCameraActions, fitAction };
  const good = await audit(t, 'good', undefined, focused);
  assert.equal(good.exitCode, 0);
  assert.deepEqual(good.results.laws, ['stationary']);
  const bad = await audit(t, 'bad', 'camera-drift', focused);
  assert.equal(bad.exitCode, 1);
  assert.deepEqual(bad.results.violations, [{ gate: 'camera-drift', stage: 'select' }]);
});

test('static topology, typography and docks can run without a camera or LOD', async t => {
  const { version, viewport, topology, docks, lod, fonts } = await fixtureContract();
  const { titles, latin, cjk } = lod.tiers[0];
  const focused = { version, viewport, topology, docks, titleProbes: { titles, latin, cjk }, fonts };
  const { exitCode, results } = await audit(t, 'good', undefined, focused);
  assert.equal(exitCode, 0, JSON.stringify(results.coverageErrors));
  assert.deepEqual(results.laws, ['topology', 'typography', 'docks']);
  assert.equal(results.checks.filter(check => check.gate === 'font-fallback').length, 2);
});

test('offline portraits decode HTML, SVG xlink and visible SVG use instances', async t => {
  const { version, viewport } = await fixtureContract();
  const images = ['#portrait', '#direct-svg-portrait', '#svg-portrait-template'];
  const { exitCode, results } = await audit(t, 'good', undefined, { version, viewport, images, offline: true });
  assert.equal(exitCode, 0, JSON.stringify(results.coverageErrors));
  assert.deepEqual(results.laws, ['assets']);
  const samples = results.checks.flatMap(check => check.images ?? []);
  assert.deepEqual(samples.map(sample => [sample.kind, sample.renderedBy]),
    [['html', 'element'], ['svg', 'element'], ['svg', 'use']]);
  assert.ok(samples.every(sample => sample.decoded && sample.width > 0 && sample.naturalWidth > 0));
  assert.equal(results.httpRequests.length, 0);
});

test('exclusion-only audit downloads and scans PNG through a dropdown', async t => {
  const { version, viewport, exclusions } = await fixtureContract();
  const [entry] = exclusions.exports;
  entry.actions = ['#export-menu', '#export-menu-png'].map(selector => ({ type: 'click', selector }));
  delete entry.action;
  const { exitCode, results } = await audit(t, 'good', undefined, { version, viewport, exclusions });
  assert.equal(exitCode, 0, JSON.stringify(results.coverageErrors));
  assert.deepEqual(results.laws, ['exclusions']);
  assert.ok(results.checks.some(check => check.stage === 'export:0' && check.pixels[0].observedPixels === 400));
});

test('good canvas passes with actual camera, PNG, CDP, editing and reload evidence', async t => {
  const { exitCode, results, out } = await audit(t, 'good');
  assert.equal(exitCode, 0, JSON.stringify(results.coverageErrors));
  assert.equal(results.coverageErrors.length, 0);
  assert.deepEqual(results.violations, []);
  assert.equal(results.httpRequests.length, 0);
  assert.equal(results.checks.filter(check => check.gate === 'lod-disclosure').length, 5);
  assert.equal(results.checks.filter(check => check.gate === 'font-fallback').length, 10);
  assert.ok(results.checks.some(check => check.gate === 'camera-drift' && check.frames >= 8));
  assert.ok(results.checks.some(check => check.gate === 'drag-persistence' && check.passed));
  for (const name of ['landing.png', 'excluded-export-0.png', 'after-drag.png', 'after-reload.png']) {
    assert.equal((await readFile(path.join(out, name))).subarray(1, 4).toString(), 'PNG');
  }
});

for (const fault of ['camera-drift', 'tinted-excluded', 'wrapped-kanban', 'title-wrap',
  'font-fallback', 'zero-noise', 'dock-overlap', 'eyelet-missing', 'arrow-overlap', 'remote-avatar']) {
  const gate = fault === 'remote-avatar' ? 'offline-assets' : fault;
  test(`${fault} independently fails ${gate}`, async t => {
    const { exitCode, results } = await audit(t, 'bad', fault);
    assert.equal(exitCode, 1, JSON.stringify(results.coverageErrors));
    assert.deepEqual([...new Set(results.violations.map(item => item.gate))], [gate]);
    const failures = results.checks.filter(check => check.gate === gate && !check.passed);
    if (fault === 'camera-drift') assert.ok(failures.some(check => check.maxDriftPx === 8));
    if (fault === 'tinted-excluded') {
      assert.ok(failures.some(check => check.stage === 'hover:computed' && check.maxSpread === 1));
      assert.ok(failures.some(check => check.stage === 'export:0' && check.pixels[0].tintedPixels === 400));
    }
    if (fault === 'title-wrap') assert.ok(failures.some(check => check.titles.some(title => title.orphanCjk === 1)));
    if (fault === 'remote-avatar') assert.equal(results.httpRequests.length, 2);
  });
}

test('an unavailable required anchor exits 2 with a coverage record', async t => {
  const scratch = await mkdtemp(path.join(tmpdir(), 'canvas-craft-contract-'));
  t.after(() => rm(scratch, { recursive: true, force: true }));
  const badContract = path.join(scratch, 'craft.json');
  const candidate = JSON.parse(await readFile(contract, 'utf8'));
  candidate.camera.anchors.push('#unknown-anchor');
  await writeFile(badContract, JSON.stringify(candidate));
  const { exitCode, results } = await audit(t, 'good', undefined, badContract);
  assert.equal(exitCode, 2);
  assert.deepEqual(results.violations, []);
  assert.match(results.coverageErrors[0].message, /rAF samples/u);
});

test('HTTP navigation is counted online and refused before any offline request', async t => {
  const html = await readFile(new URL('./fixtures/good.html', import.meta.url), 'utf8');
  const js = await readFile(new URL('./fixtures/board.js', import.meta.url), 'utf8');
  let entries = 0;
  const server = createServer((request, response) => {
    if (request.url !== '/board') {
      response.writeHead(404).end();
      return;
    }
    entries++;
    response.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' })
      .end(html.replace('<script src="board.js"></script>', () => `<script>${js}</script>`));
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve())));
  const target = new URL(`http://127.0.0.1:${server.address().port}/board`);
  const offline = await audit(t, target);
  assert.equal(offline.exitCode, 2);
  assert.match(offline.results.coverageErrors[0].message, /requires a file:/u);
  assert.equal(entries, 0);
  const scratch = await mkdtemp(path.join(tmpdir(), 'canvas-craft-online-'));
  t.after(() => rm(scratch, { recursive: true, force: true }));
  const onlineContract = path.join(scratch, 'craft.json');
  const candidate = JSON.parse(await readFile(contract, 'utf8'));
  candidate.offline = false;
  await writeFile(onlineContract, JSON.stringify(candidate));
  const { exitCode, results } = await audit(t, target, undefined, onlineContract);
  assert.equal(exitCode, 0, JSON.stringify(results.coverageErrors));
  assert.equal(results.httpRequests.filter(request => request.url === target.href).length, 2);
  assert.equal(entries, 2);
});
