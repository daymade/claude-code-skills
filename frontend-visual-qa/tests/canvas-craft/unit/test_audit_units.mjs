import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  auditExit, cameraDelta, CoverageError, enabledLaws, fontVerdict, lineMetrics, markerEdgeGap, overlapArea,
  rectDrift, rgbSpread, topologyMetrics, validateContract,
} from '../../../scripts/canvas_craft_contract.mjs';

const box = (x, y, w = 10, h = 10) => ({ x, y, w, h });
const contract = () => JSON.parse(readFileSync(new URL('../../../assets/canvas-craft.example.json', import.meta.url)));

test('zero-overlap includes touching edges, with fractional intrusion measured', () => {
  assert.equal(overlapArea(box(0, 0), box(10, 2)), 0);
  assert.equal(overlapArea(box(0, 0), box(9.75, 2)), 2);
  assert.equal(overlapArea(box(0, 0), box(2, 2, 3, 4)), 12);
  assert.equal(rectDrift(box(0, 0), box(0, 0, 11, 10)), 1);
  assert.equal(markerEdgeGap(box(12, 3, 2, 2), box(0, 0)), 2);
  assert.equal(markerEdgeGap(box(12, 16, 2, 2), box(0, 0)), null);
});

test('camera delta distinguishes drift, scale, basis and protected-anchor reflow', () => {
  const baseline = { x: 0, y: 0, sx: 1, sy: 1, basis: [1, 0, 0, 1], anchors: [box(1, 2)] };
  assert.deepEqual(cameraDelta(baseline, baseline),
    { driftPx: 0, scaleDelta: 0, basisDelta: 0, anchorDriftPx: 0 });
  assert.deepEqual(cameraDelta(baseline, {
    ...baseline, x: 3, y: 4, sx: 1.125, basis: [1.125, 0, 0, 1], anchors: [box(1.25, 2)],
  }), { driftPx: 5, scaleDelta: 0.125, basisDelta: 0.125, anchorDriftPx: 0.25 });
  assert.equal(cameraDelta(baseline, { ...baseline, basis: [0, 1, -1, 0] }).basisDelta, 1);
});

test('gray requires exact channel equality', () => {
  assert.deepEqual([[0, 0, 0], [128, 128, 128], [255, 255, 255], [128, 127, 128], [0, 255, 127]]
    .map(rgbSpread), [0, 0, 0, 1, 255]);
});

test('parent extent and sibling column alignment are separate topology constraints', () => {
  const edges = [
    { parent: 'root', child: 'a', direction: 'rightward' },
    { parent: 'a', child: 'c', direction: 'downward' },
  ];
  const siblings = [['a', 'b']];
  const healthy = { root: box(0, 0), a: box(10, 0), b: box(10, 15), c: box(20, 10) };
  assert.deepEqual(topologyMetrics(edges, siblings, healthy, 0), { reversed: [], wrapped: [] });
  const wrapped = topologyMetrics(edges, siblings, { ...healthy, b: box(20, 0) }, 0);
  assert.deepEqual(wrapped, { reversed: [], wrapped: [{ group: siblings[0], columnSpreadPx: 10 }] });
  const reversed = { ...healthy, a: box(9.5, 0), c: box(20, 9.5) };
  assert.equal(topologyMetrics(edges, siblings, reversed, 0).reversed.length, 2);
  assert.equal(topologyMetrics(edges, siblings, reversed, 0.5).reversed.length, 0);
});

test('line counting detects CJK orphans and inter-line intersections', () => {
  const glyph = (text, x, y) => ({ ...box(x, y), baseline: y + 10, text });
  const same = [glyph('规划'[0], 0, 0), glyph('规划'[1], 10, 0)];
  assert.deepEqual(lineMetrics(same), { lines: 1, orphanCjk: 0, overlapPx2: 0 });
  assert.deepEqual(lineMetrics([...same, glyph('图', 0, 8)]), { lines: 2, orphanCjk: 1, overlapPx2: 20 });
  assert.deepEqual(lineMetrics([...same, glyph('A', 0, 10)]), { lines: 2, orphanCjk: 0, overlapPx2: 0 });
});

test('font proof rejects banned and unlisted fallback plus host-only copies of embedded faces', () => {
  const face = (familyName, isCustomFont = false, glyphCount = 3) => ({ familyName, isCustomFont, glyphCount });
  const embedded = { family: 'review sans', custom: true };
  assert.deepEqual(fontVerdict([face('Review Sans', true), face('Fallback', false, 0)], [embedded], []),
    { observed: true, rejected: [] });
  const rejected = [face('Review Sans'), face('Fallback'), face('Banned', true)];
  assert.deepEqual(fontVerdict(rejected, [embedded, 'Banned'], ['banned']), { observed: true, rejected });
  assert.deepEqual(fontVerdict([], [embedded], []), { observed: false, rejected: [] });
});

test('invalid or missing required coverage produces exit 2, even alongside findings', () => {
  assert.equal(validateContract(contract()).version, 1);
  for (const field of ['camera', 'stationaryActions', 'explicitCameraActions', 'fitAction', 'fonts']) {
    const candidate = contract();
    delete candidate[field];
    assert.throws(() => validateContract(candidate), CoverageError, field);
  }
  for (const edit of [
    c => { c.stationaryActions[0].expect = {}; },
    c => { c.stationaryActions[1].id = c.stationaryActions[0].id; },
    c => { c.exclusions.exports[0].crops[0].width = 0; },
    c => { c.exclusions.exports[0].actions = [c.exclusions.exports[0].action]; },
    c => { c.exclusions.exports[0].actions = []; delete c.exclusions.exports[0].action; },
    c => { c.lod.tiers[1].titles = []; },
    c => { c.lod.zeroPattern = '['; },
    c => { c.lod.zeroPattern = '.*'; },
    c => { c.drag.markers[0].pop(); },
    c => { c.fonts.cjk = []; },
  ]) {
    const candidate = contract();
    edit(candidate);
    assert.throws(() => validateContract(candidate), CoverageError);
  }
  assert.equal(auditExit([], []), 0);
  assert.equal(auditExit(['camera-drift'], []), 1);
  assert.equal(auditExit(['camera-drift'], ['missing-font-proof']), 2);
});

test('partial contracts enable only supplied laws and validate each supplied section', () => {
  const { version, viewport, camera, stationaryActions, explicitCameraActions, fitAction, docks } = contract();
  const base = { version, viewport };
  const cameraOnly = { ...base, camera, stationaryActions, explicitCameraActions, fitAction };
  for (const [input, expected] of [
    [cameraOnly, ['stationary']],
    [{ ...base, titleProbes: ['.name'], docks }, ['typography', 'docks']],
    [{ ...base, images: ['svg image'] }, ['assets']],
  ]) {
    assert.deepEqual(Object.entries(enabledLaws(validateContract(input)))
      .filter(([, enabled]) => enabled).map(([law]) => law), expected);
  }
  assert.throws(() => validateContract(base), /at least one law/u);
  assert.throws(() => validateContract({ ...base, titleProbes: [] }), /titleProbes/u);
  assert.throws(() => validateContract({ ...base, docks: [{ against: ['.row'] }] }), /docks/u);
  const { exclusions } = contract();
  const [entry] = exclusions.exports;
  entry.actions = [entry.action, entry.action];
  delete entry.action;
  assert.doesNotThrow(() => validateContract({ ...base, exclusions }));
});
