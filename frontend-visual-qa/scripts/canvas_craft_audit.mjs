#!/usr/bin/env node
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { parseArgs } from 'node:util';
import {
  auditExit, cameraDelta, CoverageError, enabledLaws, fontVerdict, lineMetrics, markerEdgeGap,
  overlapArea, rectDrift, rgbSpread, topologyMetrics, validateContract,
} from './canvas_craft_contract.mjs';
import {
  act, cameraProbe, observeState, openBrowser, readBoxes, readImages, readPaint, scanPng,
  titleGeometry, visibleZeroes, waitForFrames,
} from './canvas_craft_browser.mjs';

const PNG_SIGNATURE = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
const usage = 'Usage: node canvas_craft_audit.mjs --target <file-or-http-url> --contract <craft.json> --out <evidence-dir> [--cdp-url <url>]';

class CanvasAudit {
  constructor(page, cdp, contract, output, result) {
    Object.assign(this, { page, cdp, contract, output, result });
  }

  check(gate, stage, passed, metrics) {
    const observation = { gate, stage, passed, ...metrics };
    this.result.checks.push(observation);
    if (!passed) this.result.violations.push({ gate, stage });
  }

  need(value, message) {
    if (!value) throw new CoverageError(message);
    return value;
  }

  async capture(name, clip) {
    const filename = `${name}.png`;
    const buffer = await this.page.screenshot({ path: path.join(this.output, filename), clip, scale: 'css' });
    this.result.screenshots.push(filename);
    return buffer;
  }

  async camera(command = 'once') {
    const value = await this.page.evaluate(cameraProbe, { camera: this.contract.camera, command });
    if (command !== 'start') this.need(value, 'Camera projection or protected anchors are unobservable');
    return value;
  }

  async frame(count = this.contract.camera?.settleFrames ?? 3) {
    this.need(await this.page.evaluate(waitForFrames, { count, timeoutMs: this.contract.timeoutMs ?? 3000 }),
      `Browser did not render ${count} animation frames`);
  }

  async state(condition, action, changed = false) {
    const before = await this.page.evaluate(observeState, { condition });
    this.need(condition.read === 'count' || before.count <= 1, `Ambiguous state selector: ${condition.selector}`);
    if (changed) this.need(!before.matches, `Precondition already equals expected state: ${condition.selector}`);
    await act(this.page, action);
    try {
      await this.page.waitForFunction(observeState, { condition, wait: true });
    } catch (error) {
      if (error.name !== 'TimeoutError') throw error;
    }
    const after = await this.page.evaluate(observeState, { condition });
    this.need(condition.read === 'count' || after.count <= 1, `Ambiguous state selector: ${condition.selector}`);
    return { before, after, expected: condition.equals };
  }

  async cameraJourney() {
    const { stationaryActions, explicitCameraActions, fitAction } = this.contract;
    for (const { id, action, expect } of stationaryActions) {
      await this.camera('start');
      let state;
      let frames;
      try {
        state = await this.state(expect, action, true);
        await this.frame(Math.max(8, this.contract.camera.settleFrames ?? 3));
      } finally {
        frames = await this.camera('stop');
      }
      this.need(frames.length >= 8 && frames.every(Boolean), `Incomplete rAF samples for ${id}`);
      const deltas = frames.map(frame => cameraDelta(frames[0], frame));
      const max = key => Math.max(...deltas.map(delta => delta[key]));
      const maxDriftPx = max('driftPx');
      const maxScaleDelta = max('scaleDelta');
      const maxBasisDelta = max('basisDelta');
      const maxAnchorDriftPx = max('anchorDriftPx');
      this.check('camera-drift', id, !maxDriftPx && !maxScaleDelta && !maxBasisDelta && !maxAnchorDriftPx,
        { maxDriftPx, maxScaleDelta, maxBasisDelta, maxAnchorDriftPx, frames: frames.length });
      this.check('stationary-state', id, state.after.matches, state);
    }
    await act(this.page, fitAction);
    await this.frame();
    const fit = await this.camera();
    for (const [index, action] of explicitCameraActions.entries()) {
      const before = await this.camera();
      await act(this.page, action);
      await this.frame();
      const delta = cameraDelta(before, await this.camera());
      this.check('explicit-camera', index, delta.driftPx > 0 || delta.scaleDelta > 0, delta);
    }
    await act(this.page, fitAction);
    await this.frame();
    const delta = cameraDelta(fit, await this.camera());
    this.check('camera-fit', 'restore', Object.values(delta).every(value => value === 0), delta);
  }

  async checkPng(stage, buffer, crops) {
    this.need(buffer.subarray(0, 8).equals(PNG_SIGNATURE), `Expected PNG at ${stage}`);
    const pixels = await this.page.evaluate(scanPng, { base64: buffer.toString('base64'), crops });
    this.need(pixels.every(result => !result.outOfBounds && result.observedPixels > 0),
      `PNG crops require in-bounds visible pixels: ${stage}`);
    this.check('tinted-excluded', stage, pixels.every(result => result.maxSpread === 0), { pixels });
  }

  async exclusions() {
    const { rest, hover, selected, exports } = this.contract.exclusions;
    const paint = async (phase, regions) => {
      for (const [index, selector] of regions.entries()) {
        const matches = await this.page.evaluate(readPaint, selector);
        this.need(matches.length > 0, `No rendered exclusion regions for ${phase}: ${selector}`);
        for (const [match, metrics] of matches.entries()) {
          const { x, y, width, height, paints } = metrics;
          const viewport = this.contract.viewport;
          const left = Math.floor(x), top = Math.floor(y);
          const right = Math.ceil(x + width), bottom = Math.ceil(y + height);
          this.need(left >= 0 && top >= 0 && right <= viewport.width && bottom <= viewport.height
            && right > left && bottom > top, `Exclusion crop is outside viewport: ${phase} ${selector}`);
          const colors = paints.map(({ rgb, ...details }) => ({ ...details, spread: rgbSpread(rgb) }));
          const maxSpread = Math.max(0, ...colors.map(color => color.spread));
          this.check('tinted-excluded', `${phase}:computed`, maxSpread === 0, {
            selector, match, maxSpread, findings: colors.filter(color => color.spread > 0).slice(0, 20),
          });
          const buffer = await this.capture(`excluded-${phase}-${index}-${match}`,
            { x: left, y: top, width: right - left, height: bottom - top });
          await this.checkPng(`${phase}:screenshot:${index}:${match}`, buffer);
        }
      }
    };
    // Clear residual pointer hover from the camera journey.
    await this.page.mouse.move(-1, -1);
    await this.frame();
    await paint('rest', rest);
    await act(this.page, hover.action);
    await this.frame();
    await paint('hover', hover.regions);
    const state = await this.state(selected.expect, selected.action, true);
    this.check('exclusion-selection', 'selected', state.after.matches, state);
    if (state.after.matches) await paint('selected', selected.regions);
    for (const [index, entry] of exports.entries()) {
      const actions = entry.actions ?? [entry.action];
      for (const step of actions.slice(0, -1)) await act(this.page, step);
      const [download] = await Promise.all([
        this.page.waitForEvent('download'),
        act(this.page, actions.at(-1)),
      ]);
      const output = `excluded-export-${index}.png`;
      const location = path.join(this.output, output);
      await download.saveAs(location);
      this.result.screenshots.push(output);
      await this.checkPng(`export:${index}`, await readFile(location), entry.crops);
    }
  }

  async boxes(selectors) {
    return this.page.evaluate(readBoxes, [...new Set(selectors)]);
  }

  async topology() {
    const { edges, siblings, epsilonPx } = this.contract.topology;
    const boxes = await this.boxes([...edges.flatMap(edge => [edge.parent, edge.child]), ...siblings.flat()]);
    const scale = this.contract.camera ? await this.camera() : { sx: 1, sy: 1 };
    const world = Object.fromEntries(Object.entries(boxes).map(([selector, matches]) => {
      this.need(matches.length === 1, `Expected one visible topology node: ${selector}`);
      const [{ x, y, w, h }] = matches;
      return [selector, { x: x / scale.sx, y: y / scale.sy, w: w / scale.sx, h: h / scale.sy }];
    }));
    const metrics = topologyMetrics(edges, siblings, world, epsilonPx);
    this.check('topology-direction', 'fit', !metrics.reversed.length, { reversed: metrics.reversed });
    this.check('wrapped-kanban', 'fit', !metrics.wrapped.length, { wrapped: metrics.wrapped });
  }

  async typography(tier, stage) {
    const titles = await this.page.evaluate(titleGeometry, tier.titles);
    for (const selector of tier.titles) {
      this.need(titles.some(title => title.selector === selector), `Missing title geometry: ${stage} ${selector}`);
    }
    const metrics = titles.map(({ selector, glyphs, sizes }) => {
      this.need(glyphs.length, `No rendered title glyphs: ${stage} ${selector}`);
      return { selector, sizes, ...lineMetrics(glyphs) };
    });
    this.check('title-wrap', stage,
      metrics.every(title => title.lines === 1 && title.orphanCjk === 0 && title.overlapPx2 === 0),
      { maxTitleLines: Math.max(...metrics.map(title => title.lines)), titles: metrics });
    const titleSizes = [...new Set(metrics.flatMap(title => title.sizes))];
    this.check('title-size', stage, titleSizes.length === 1, { titleSizes });
    if (!tier.latin) return;
    const { root } = await this.cdp.send('DOM.getDocument');
    for (const [script, expression] of [['latin', /\p{Script=Latin}/u], ['cjk', /\p{Script=Han}/u]]) {
      const selector = tier[script];
      const probe = this.page.locator(selector);
      const isTitle = await probe.count() === 1 && await probe.evaluate((node, selectors) =>
        selectors.some(titleSelector => node.closest(titleSelector)), tier.titles);
      this.need(isTitle && await probe.isVisible() && expression.test(await probe.textContent()),
        `Missing visible ${script} title probe: ${stage} ${selector}`);
      const { nodeId } = await this.cdp.send('DOM.querySelector', { nodeId: root.nodeId, selector });
      this.need(nodeId, `CDP could not resolve font probe: ${selector}`);
      const { fonts } = await this.cdp.send('CSS.getPlatformFontsForNode', { nodeId });
      const { observed, rejected } = fontVerdict(fonts, this.contract.fonts[script], this.contract.fonts.banned);
      this.need(observed, `CDP returned no rendered glyphs: ${selector}`);
      this.check('font-fallback', `${stage}:${script}`, !rejected.length, { selector, fonts, rejected });
    }
  }

  async lod() {
    const { tiers, steps, zeroScope, zeroPattern } = this.contract.lod;
    const route = [0, 1, 2, 1, 0];
    const observed = new Set();
    const probes = [...new Set(tiers.flatMap(tier => [...tier.visible, ...tier.hidden]))];
    let previousScale;
    for (const [index, level] of route.entries()) {
      if (index) await act(this.page, steps[index - 1]);
      await this.frame();
      await this.page.waitForFunction(() => document.fonts.status === 'loaded');
      const tier = tiers[level];
      const stage = `lod-${index}-tier-${level}`;
      const { sx, sy } = await this.camera();
      const boxes = await this.boxes(probes);
      for (const selector of probes) {
        if (boxes[selector].length) observed.add(selector);
      }
      const missing = tier.visible.filter(selector => !boxes[selector].length);
      const unexpected = tier.hidden.filter(selector => boxes[selector].length);
      const direction = index <= 2 ? 1 : -1;
      const scaleChanged = !index || ((sx - previousScale.sx) * direction > 0
        && (sy - previousScale.sy) * direction > 0);
      this.check('lod-disclosure', stage, !missing.length && !unexpected.length && scaleChanged,
        { level, sx, sy, scaleChanged, missing, unexpected });
      previousScale = { sx, sy };
      const zeroes = await this.page.evaluate(visibleZeroes, { scope: zeroScope, pattern: zeroPattern });
      this.need(zeroes, `Zero-count scope is unobservable: ${zeroScope}`);
      this.check('zero-noise', stage, !zeroes.length, { matches: zeroes });
      if (!missing.length) await this.typography(tier, stage);
      await this.capture(stage);
    }
    for (const selector of tiers.flatMap(tier => tier.hidden)) {
      this.need(observed.has(selector), `LOD hidden selector never appears on the declared route: ${selector}`);
    }
  }

  async clearance(item, gate, stage) {
    const targets = await this.boxes([item.selector, ...item.against]);
    const owners = targets[item.selector];
    if (gate === 'dock-overlap') this.need(owners.length === 1, `Expected one visible dock: ${item.selector}`);
    const obstacles = item.against.flatMap(selector => this.need(targets[selector].length && targets[selector],
      `No visible clearance obstacle: ${selector}`));
    const maxAreaPx2 = Math.max(0, ...owners.flatMap(owner => obstacles.map(box => overlapArea(owner, box))));
    this.check(gate, stage, owners.length === 1 && maxAreaPx2 === 0,
      { selector: item.selector, visibleMatches: owners.length, maxAreaPx2 });
  }

  async markerSnapshot(stage, markerPairs, forbiddenWires) {
    const pairs = [];
    for (const markers of markerPairs) {
      const endpoints = [];
      for (const marker of markers) {
        const boxes = await this.boxes([marker.selector, marker.owner]);
        const [owner] = boxes[marker.owner];
        this.need(owner && boxes[marker.owner].length === 1, `Missing unambiguous marker owner: ${marker.owner}`);
        const [mark] = boxes[marker.selector];
        const edgeGapPx = mark ? markerEdgeGap(mark, owner) : null;
        // Preserve the measured relation to its owner across drag, undo and reload.
        if (mark) {
          endpoints.push({ x: mark.x - owner.x, y: mark.y - owner.y, w: mark.w, h: mark.h });
          await this.clearance(marker, 'marker-clearance', stage);
          const maximum = marker.maxEdgeGapPx ?? 12;
          this.check('marker-edge', stage, edgeGapPx !== null && edgeGapPx <= maximum,
            { selector: marker.selector, edgeGapPx, maxEdgeGapPx: maximum });
        }
        this.check('eyelet-missing', stage, boxes[marker.selector].length === 1,
          { selector: marker.selector, visibleMatches: boxes[marker.selector].length, edgeGapPx });
      }
      pairs.push(endpoints);
    }
    const wires = await this.boxes(forbiddenWires);
    this.check('cross-board-wire', stage, Object.values(wires).every(items => !items.length), { wires });
    return pairs;
  }

  async manipulationSnapshot(stage) {
    const { drag, docks = [] } = this.contract;
    for (const item of docks) await this.clearance(item, 'dock-overlap', stage);
    const pairs = await this.markerSnapshot(stage, drag.markers, drag.forbiddenWires);
    for (const label of drag.labels) {
      await this.clearance(label, 'arrow-overlap', stage);
      const leader = this.page.locator(label.leader);
      this.check('arrow-leader', stage, await leader.count() === 1 && await leader.isVisible(),
        { selector: label.leader });
    }
    const boxes = await this.boxes([drag.target]);
    this.need(boxes[drag.target].length === 1, `Missing unique drag target: ${drag.target}`);
    return { target: boxes[drag.target][0], pairs };
  }

  async manipulation() {
    const { drag, fitAction } = this.contract;
    if (fitAction) {
      await act(this.page, fitAction);
      await this.frame();
    }
    const before = await this.manipulationSnapshot('before-drag');
    const markerDrift = (snapshot, stage) => {
      for (const [index, pair] of snapshot.pairs.entries()) {
        if (before.pairs[index].length !== 2 || pair.length !== 2) continue;
        const maxDriftPx = Math.max(...pair.map((mark, side) => rectDrift(mark, before.pairs[index][side])));
        this.check('marker-attachment', stage, maxDriftPx === 0, { pair: index, maxDriftPx });
      }
    };
    const move = () => act(this.page, drag.action, async fraction => {
      await this.frame(1);
      const stage = `drag-${fraction}`;
      markerDrift(await this.manipulationSnapshot(stage), stage);
    });
    await move();
    await this.frame();
    const after = await this.manipulationSnapshot('after-drag');
    markerDrift(after, 'after-drag');
    const movementPx = rectDrift(before.target, after.target);
    this.check('drag-movement', 'after-drag', movementPx > 0, { movementPx });
    await this.capture('after-drag');
    await act(this.page, drag.undo);
    await this.frame();
    const undo = await this.manipulationSnapshot('after-undo');
    markerDrift(undo, 'after-undo');
    const undoDriftPx = rectDrift(before.target, undo.target);
    this.check('drag-undo', 'after-undo', undoDriftPx === 0, { driftPx: undoDriftPx });

    await move();
    await this.frame();
    const persisted = await this.manipulationSnapshot('before-reload');
    await this.page.reload({ waitUntil: 'load' });
    await this.frame();
    const restored = await this.manipulationSnapshot('after-reload');
    const driftPx = rectDrift(persisted.target, restored.target);
    this.check('drag-persistence', 'after-reload', driftPx === 0
      && rectDrift(before.target, persisted.target) > 0, { driftPx });
    markerDrift(restored, 'after-reload');
    await this.capture('after-reload');
  }

  async images(stage) {
    for (const selector of this.contract.images ?? []) {
      const images = await this.page.locator(selector).evaluateAll(readImages);
      this.need(images.length && images.every(image => image.image), `Expected image elements: ${selector}`);
      this.check('offline-assets', stage, images.every(item => item.visible && item.decoded && item.naturalWidth > 0
        && (!this.contract.offline || item.embedded)), { selector, images });
    }
  }
}

async function run() {
  const result = { version: 1, checks: [], violations: [], coverageErrors: [], screenshots: [], httpRequests: [] };
  let output, browser, context;
  try {
    const { values } = parseArgs({ options: {
      target: { type: 'string' }, contract: { type: 'string' }, out: { type: 'string' },
      'cdp-url': { type: 'string' }, help: { type: 'boolean' },
    } });
    if (values.help) {
      console.log(usage);
      return;
    }
    if (values.out) {
      output = path.resolve(values.out);
      await mkdir(output, { recursive: true });
    }
    if (!(output && values.target && values.contract)) throw new CoverageError(usage);
    const target = new URL(values.target);
    if (!['file:', 'http:', 'https:'].includes(target.protocol)) throw new CoverageError('Unsupported target protocol');
    const contract = validateContract(JSON.parse(await readFile(values.contract, 'utf8')));
    const laws = enabledLaws(contract);
    result.target = target.href;
    result.viewport = contract.viewport;
    result.laws = Object.keys(laws).filter(key => laws[key]);
    if (contract.offline && target.protocol !== 'file:') {
      throw new CoverageError('offline:true requires a file: target to guarantee zero HTTP/HTTPS requests');
    }
    browser = await openBrowser(values['cdp-url']);
    result.browserVersion = browser.version();
    context = await browser.newContext({
      viewport: contract.viewport, deviceScaleFactor: 1, acceptDownloads: true, serviceWorkers: 'block',
    });
    context.setDefaultTimeout(contract.timeoutMs ?? 3000);
    context.setDefaultNavigationTimeout(contract.timeoutMs ?? 3000);
    const page = await context.newPage();
    context.on('request', request => {
      if (/^https?:/iu.test(request.url())) {
        result.httpRequests.push({ url: request.url(), resourceType: request.resourceType() });
      }
    });
    if (contract.offline) {
      await context.route(/^https?:/iu, route => route.abort());
    }
    await page.goto(target.href, { waitUntil: 'load' });
    let cdp;
    if (laws.lod || laws.typography) {
      await page.waitForFunction(() => document.fonts.status === 'loaded');
      if (contract.fonts) {
        cdp = await context.newCDPSession(page);
        await cdp.send('DOM.enable');
        await cdp.send('CSS.enable');
      }
    }
    const audit = new CanvasAudit(page, cdp, contract, output, result);
    await audit.frame();
    await audit.capture('landing');
    if (laws.assets) await audit.images('landing');
    if (laws.stationary) await audit.cameraJourney();
    if (laws.topology) await audit.topology();
    if (laws.typography) {
      const probes = contract.titleProbes;
      await audit.typography(Array.isArray(probes) ? { titles: probes } : probes, 'static');
    }
    if (laws.exclusions) await audit.exclusions();
    if (laws.lod) await audit.lod();
    if (laws.drag) {
      await audit.manipulation();
      if (laws.assets) await audit.images('after-reload');
    } else if (laws.docks) {
      for (const dock of contract.docks) await audit.clearance(dock, 'dock-overlap', 'current');
    }
    if (laws.markers) {
      for (const step of contract.markers.actions ?? []) await act(page, step);
      await audit.frame();
      await audit.markerSnapshot('current', contract.markers.pairs, contract.markers.forbiddenWires);
    }
    if (laws.assets) audit.check('offline-assets', 'network', !contract.offline || result.httpRequests.length === 0,
      { httpRequests: result.httpRequests.length });
  } catch (error) {
    result.coverageErrors.push({ type: error.name, message: error.message });
  } finally {
    try {
      await context?.close();
      await browser?.close();
    } catch (error) {
      result.coverageErrors.push({ type: error.name, message: error.message });
    }
  }
  result.exitCode = auditExit(result.violations, result.coverageErrors);
  if (output) {
    try {
      await writeFile(path.join(output, 'audit_results.json'), JSON.stringify(result, null, 2) + '\n');
    } catch (error) {
      console.error(error.message);
      process.exitCode = 2;
      return;
    }
  }
  if (result.coverageErrors.length) console.error(result.coverageErrors.map(error => error.message).join('\n'));
  const gates = [...new Set(result.violations.map(item => item.gate))];
  console.log(JSON.stringify({ exitCode: result.exitCode, checks: result.checks.length, gates }));
  process.exitCode = result.exitCode;
}

await run();
