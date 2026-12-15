export class CoverageError extends Error {}

function requireCoverage(condition, field) {
  if (!condition) throw new CoverageError(`Missing or invalid coverage: ${field}`);
}

const string = value => typeof value === 'string' && value.trim().length > 0;
const number = Number.isFinite;
const list = (value, predicate, min = 1) => Array.isArray(value)
  && value.length >= min && value.every(predicate);
const selectors = (value, min = 1) => list(value, string, min) && new Set(value).size === value.length;

function action(value) {
  if (!value) return false;
  const { type, selector, key, dx, dy } = value;
  switch (type) {
    case 'click':
    case 'hover': return string(selector);
    case 'fill':
    case 'select': return string(selector) && typeof value.value === 'string';
    case 'press': return string(key) && (selector === undefined || string(selector));
    case 'wheel':
    case 'drag': return string(selector) && number(dx) && number(dy) && (dx !== 0 || dy !== 0);
    default: return false;
  }
}

function state(value) {
  if (!value || !string(value.selector) || !Object.hasOwn(value, 'equals')) return false;
  switch (value.read) {
    case 'visible': return typeof value.equals === 'boolean';
    case 'count': return Number.isInteger(value.equals) && value.equals >= 0;
    case 'attribute': return string(value.name) && (value.equals === null || typeof value.equals === 'string');
    case 'text':
    case 'value': return typeof value.equals === 'string';
    default: return false;
  }
}

const fontList = value => list(value, face => string(face) || (string(face?.family)
  && (face.custom === undefined || typeof face.custom === 'boolean')));

// A supplied law section requests coverage. Shared camera metadata can also
// support topology and LOD without requesting the stationary journey.
export function enabledLaws(c) {
  return {
    stationary: c.stationaryActions !== undefined || c.explicitCameraActions !== undefined
      || (c.camera !== undefined && c.lod === undefined && c.topology === undefined),
    topology: c.topology !== undefined,
    exclusions: c.exclusions !== undefined,
    typography: c.titleProbes !== undefined,
    lod: c.lod !== undefined,
    docks: c.docks !== undefined,
    drag: c.drag !== undefined,
    markers: c.markers !== undefined,
    assets: c.images !== undefined || c.offline === true,
  };
}

function validateCamera(c) {
  requireCoverage(c.camera && string(c.camera.selector) && ['css', 'svg'].includes(c.camera.mode)
    && (c.camera.anchors === undefined || selectors(c.camera.anchors)), 'camera selector, mode and anchors');
  requireCoverage(c.camera.settleFrames === undefined || (Number.isInteger(c.camera.settleFrames)
    && c.camera.settleFrames >= 3 && c.camera.settleFrames <= 120), 'camera.settleFrames');
}

function validateStationary(c) {
  requireCoverage(selectors(c.camera.anchors), 'camera.anchors');
  requireCoverage(list(c.stationaryActions, item => string(item?.id) && action(item.action)
    && item.action.type !== 'wheel' && state(item.expect))
    && new Set(c.stationaryActions.map(item => item.id)).size === c.stationaryActions.length,
  'stationaryActions (unique id, action and expected changed state)');
  requireCoverage(list(c.explicitCameraActions, action), 'explicitCameraActions');
  requireCoverage(action(c.fitAction), 'fitAction');
}

function validateExclusions(c) {
  const ex = c.exclusions;
  requireCoverage(ex && selectors(ex.rest), 'exclusions.rest');
  requireCoverage(ex.hover?.action?.type === 'hover' && action(ex.hover.action)
    && selectors(ex.hover.regions), 'exclusions.hover');
  requireCoverage(action(ex.selected?.action) && state(ex.selected.expect)
    && selectors(ex.selected.regions), 'exclusions.selected');
  requireCoverage(list(ex.exports, item => item
    && (item.actions === undefined ? action(item.action) : item.action === undefined && list(item.actions, action))
    && list(item.crops, crop => crop
    && ['x', 'y', 'width', 'height'].every(key => Number.isInteger(crop[key]) && crop[key] >= 0)
    && crop.width > 0 && crop.height > 0)), 'exclusions.exports (download action and PNG pixel crops)');
}

function validateTopology(c) {
  const topology = c.topology;
  requireCoverage(topology && number(topology.epsilonPx) && topology.epsilonPx >= 0
    && topology.epsilonPx <= 1, 'topology.epsilonPx (0–1)');
  requireCoverage(list(topology.edges, item => string(item?.parent) && string(item.child)
    && item.parent !== item.child && ['rightward', 'downward'].includes(item.direction)), 'topology.edges');
  requireCoverage(list(topology.siblings, group => selectors(group, 2)), 'topology.siblings');
}

function validateLod(c) {
  const lod = c.lod;
  requireCoverage(lod && Array.isArray(lod.tiers) && lod.tiers.length === 3
    && lod.tiers.every(tier => selectors(tier?.visible) && selectors(tier.hidden)
      && tier.visible.every(selector => !tier.hidden.includes(selector))
      && selectors(tier.titles) && string(tier.latin) && string(tier.cjk)), 'LOD 0, 1 and 2 selectors');
  requireCoverage(Array.isArray(lod.steps) && lod.steps.length === 4
    && lod.steps.every(action), 'lod.steps (0 → 1 → 2 → 1 → 0)');
  requireCoverage(string(lod.zeroPattern) && string(lod.zeroScope), 'lod.zeroPattern and lod.zeroScope');
  try {
    requireCoverage(!new RegExp(lod.zeroPattern, 'u').test(''), 'lod.zeroPattern (must not match empty text)');
  } catch (error) {
    if (error instanceof CoverageError) throw error;
    throw new CoverageError('Invalid lod.zeroPattern');
  }
}

function validateFonts(c) {
  requireCoverage(c.fonts && ['latin', 'cjk'].every(key => fontList(c.fonts[key]))
    && list(c.fonts.banned, string, 0), 'platform font allowlists and banned families');
}

function validateMarkers(pairs, forbiddenWires, field) {
  requireCoverage(list(pairs, pair => list(pair, marker => string(marker?.selector)
    && string(marker.owner) && selectors(marker.against)
    && (marker.maxEdgeGapPx === undefined || (number(marker.maxEdgeGapPx) && marker.maxEdgeGapPx >= 0)), 2)
    && pair.length === 2 && pair[0].selector !== pair[1].selector
    && pair[0].owner !== pair[1].owner), `${field} (paired selectors, owners and obstacles)`);
  requireCoverage(selectors(forbiddenWires), `${field} forbidden wire selectors`);
}

function validateDrag(c) {
  const drag = c.drag;
  requireCoverage(drag?.action?.type === 'drag' && action(drag.action) && action(drag.undo)
    && string(drag.target), 'drag action, moving target and undo');
  validateMarkers(drag.markers, drag.forbiddenWires, 'drag.markers');
  requireCoverage(list(drag.labels, item => string(item?.selector) && string(item.leader)
    && selectors(item.against)), 'drag.labels (label, leader and obstacles)');
}

export function validateContract(c) {
  requireCoverage(c?.version === 1, 'version (expected 1)');
  requireCoverage(c.viewport && ['width', 'height'].every(key => Number.isInteger(c.viewport[key])
    && c.viewport[key] > 0 && c.viewport[key] <= 8192), 'viewport');
  requireCoverage(c.timeoutMs === undefined || (Number.isInteger(c.timeoutMs)
    && c.timeoutMs >= 100 && c.timeoutMs <= 60000), 'timeoutMs');
  const laws = enabledLaws(c);
  requireCoverage(Object.values(laws).some(Boolean), 'at least one law');
  if (c.camera !== undefined || laws.stationary || laws.lod) validateCamera(c);
  if (c.fitAction !== undefined) requireCoverage(action(c.fitAction), 'fitAction');
  if (laws.stationary) validateStationary(c);
  if (laws.exclusions) validateExclusions(c);
  if (laws.topology) validateTopology(c);
  if (laws.lod) validateLod(c);
  const staticFonts = laws.typography && !Array.isArray(c.titleProbes);
  if (laws.typography) {
    requireCoverage(staticFonts
      ? selectors(c.titleProbes?.titles) && string(c.titleProbes.latin) && string(c.titleProbes.cjk)
      : selectors(c.titleProbes), 'titleProbes (title selectors or a static title and font probe object)');
  }
  if (c.fonts !== undefined || laws.lod || staticFonts) {
    requireCoverage(laws.lod || staticFonts, 'font probe selectors');
    validateFonts(c);
  }
  if (laws.docks) requireCoverage(list(c.docks, item => string(item?.selector) && selectors(item.against)), 'docks');
  if (laws.drag) validateDrag(c);
  if (laws.markers) {
    const markers = c.markers;
    requireCoverage(markers && (markers.actions === undefined || list(markers.actions, action)), 'markers.actions');
    validateMarkers(markers.pairs, markers.forbiddenWires, 'markers.pairs');
  }
  requireCoverage(c.offline === undefined || typeof c.offline === 'boolean', 'offline');
  if (c.images !== undefined) requireCoverage(selectors(c.images), 'images');
  return c;
}

export function rgbSpread([r, g, b]) {
  return Math.max(r, g, b) - Math.min(r, g, b);
}

export function overlapArea(a, b) {
  return Math.max(0, Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x))
    * Math.max(0, Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y));
}

export const pointDrift = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
export const rectDrift = (a, b) => Math.max(pointDrift(a, b), Math.abs(a.w - b.w), Math.abs(a.h - b.h));

export function markerEdgeGap(mark, owner) {
  const sharedY = Math.min(mark.y + mark.h, owner.y + owner.h) > Math.max(mark.y, owner.y);
  const sharedX = Math.min(mark.x + mark.w, owner.x + owner.w) > Math.max(mark.x, owner.x);
  const gaps = [];
  if (sharedY) gaps.push(Math.abs(mark.x + mark.w - owner.x), Math.abs(mark.x - owner.x - owner.w));
  if (sharedX) gaps.push(Math.abs(mark.y + mark.h - owner.y), Math.abs(mark.y - owner.y - owner.h));
  return gaps.length ? Math.min(...gaps) : null;
}

export function cameraDelta(base, frame) {
  return {
    driftPx: pointDrift(base, frame),
    scaleDelta: Math.max(Math.abs(base.sx - frame.sx), Math.abs(base.sy - frame.sy)),
    basisDelta: Math.max(...base.basis.map((value, index) => Math.abs(value - frame.basis[index]))),
    anchorDriftPx: Math.max(...base.anchors.map((anchor, index) => rectDrift(anchor, frame.anchors[index]))),
  };
}

export function topologyMetrics(edges, siblings, boxes, epsilonPx) {
  const reversed = edges.map(edge => {
    const parent = boxes[edge.parent];
    const child = boxes[edge.child];
    const gap = edge.direction === 'rightward'
      ? child.x - parent.x - parent.w
      : child.y - parent.y - parent.h;
    return { ...edge, gap };
  }).filter(edge => edge.gap < -epsilonPx);
  const wrapped = siblings.map(group => {
    const xs = group.map(selector => boxes[selector].x);
    return { group, columnSpreadPx: Math.max(...xs) - Math.min(...xs) };
  }).filter(group => group.columnSpreadPx > epsilonPx);
  return { reversed, wrapped };
}

const han = /^\p{Script=Han}$/u;

export function lineMetrics(glyphs) {
  const lines = [];
  for (const glyph of [...glyphs].sort((a, b) => a.baseline - b.baseline || a.x - b.x)) {
    let line = lines.find(item => Math.abs(item.baseline - glyph.baseline) <= 0.5);
    if (!line) {
      line = { baseline: glyph.baseline, glyphs: [] };
      lines.push(line);
    }
    line.glyphs.push(glyph);
  }
  const orphanCjk = lines.length > 1
    ? lines.filter(line => line.glyphs.length === 1 && han.test(line.glyphs[0].text)).length
    : 0;
  let overlapPx2 = 0;
  for (const [index, line] of lines.entries()) {
    for (const other of lines.slice(index + 1)) {
      for (const a of line.glyphs) {
        for (const b of other.glyphs) overlapPx2 = Math.max(overlapPx2, overlapArea(a, b));
      }
    }
  }
  return { lines: lines.length, orphanCjk, overlapPx2 };
}

export function fontVerdict(fonts, allowed, banned) {
  const used = fonts.filter(font => font.glyphCount > 0);
  const normalize = family => family.trim().toLowerCase();
  const rejected = used.filter(font => banned.some(name => normalize(name) === normalize(font.familyName))
    || !allowed.some(entry => {
      const { family, custom } = typeof entry === 'string' ? { family: entry } : entry;
      return normalize(family) === normalize(font.familyName)
        && (custom === undefined || font.isCustomFont === custom);
    }));
  return { observed: used.length > 0, rejected };
}

export function auditExit(violations, coverageErrors) {
  return coverageErrors.length ? 2 : Number(violations.length > 0);
}
