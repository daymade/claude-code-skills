#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { counts, imageProof, stateImages, specCoverage, viewKey, viewportSize, captureDpr, digestPattern, options, packetDigest, readJson, sha256 } from "./visual_review_contract.mjs";

const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const text = (value) => typeof value === "string" && value.length > 0;
const count = (value) => Number.isSafeInteger(value) && value >= 0;
const digest = (value) => typeof value === "string" && digestPattern.test(value);
const proof = (value) => object(value) && text(value.image_id) && digest(value.sha256);

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

function validatePacket(packet) {
  assert(object(packet) && packet.schema_version === 1 && Array.isArray(packet.states)
    && packet.states.length, "invalid_packet");
  const files = new Set();
  const views = new Set();
  for (const state of packet.states) {
    assert(object(state) && text(state.state_id) && viewportSize(state.viewport)
      && (state.error === null || text(state.error)) && Array.isArray(state.crops), "invalid_state");
    const view = viewKey(state.state_id, state.viewport);
    assert(!views.has(view), "duplicate_view");
    views.add(view);
    assert(state.cardinality === null || (object(state.cardinality)
      && count(state.cardinality.observed_count) && count(state.cardinality.min_count)
      && typeof state.cardinality.passed === "boolean"), "invalid_cardinality");
    assert((state.error !== null && state.physics === null)
      || (object(state.physics) && counts.every((key) => count(state.physics[key]))), "invalid_physics");
    assert(state.full_shot !== null || state.error !== null, "missing_full_shot");
    if (state.full_shot !== null) {
      assert(object(state.full_shot), "invalid_full_shot");
    }
    for (const crop of state.crops) {
      assert(object(crop) && crop.state_id === state.state_id && viewportSize(crop.viewport) && viewKey(crop.state_id, crop.viewport) === view
        && text(crop.zone) && object(crop.css_rect)
        && ["x", "y", "width", "height"].every((key) =>
          Number.isFinite(crop.css_rect[key]) && crop.css_rect[key] >= 0)
        && crop.css_rect.width > 0 && crop.css_rect.height > 0, "invalid_crop");
    }
    for (const image of [state.full_shot, ...state.crops].filter((item) => item !== null)) {
      assert(object(image) && text(image.crop_id) && digest(image.sha256)
        && count(image.pixel_size?.width) && image.pixel_size.width > 0
        && count(image.pixel_size?.height) && image.pixel_size.height > 0 && text(image.rel_path)
        && /^[\w-]+(?:\/[\w-]+)*\.png$/.test(image.rel_path)
        && !files.has(image.rel_path), "invalid_image");
      files.add(image.rel_path);
    }
  }
}

function verifyCoverage(states, { spec_views, spec_cardinality }, add) {
  assert(Array.isArray(spec_views) && spec_views.length && spec_views.every((view) =>
    text(view?.state_id) && viewportSize(view.viewport)) && Array.isArray(spec_cardinality)
    && spec_cardinality.every((floor) => text(floor?.state_id) && text(floor.selector)
      && count(floor.min_count)), "invalid_spec_coverage");
  const views = new Map(states.map((state) => [viewKey(state.state_id, state.viewport), state]));
  const floors = new Map(spec_cardinality.map((floor) => [floor.state_id, floor]));
  assert(new Set(spec_views.map((view) => viewKey(view.state_id, view.viewport))).size === spec_views.length
    && floors.size === spec_cardinality.length && spec_cardinality.every((floor) =>
      spec_views.some((view) => view.state_id === floor.state_id)), "invalid_spec_coverage");
  for (const view of spec_views) {
    const state = views.get(viewKey(view.state_id, view.viewport));
    const floor = floors.get(view.state_id);
    if (!state) add("missing_spec_view", view);
    else if (floor && (state.cardinality?.selector !== floor.selector
      || state.cardinality.min_count !== floor.min_count
      || state.cardinality.passed !== true
      || state.cardinality.observed_count < floor.min_count)) add("spec_cardinality", view);
  }
}

function imageFile(directory, relative) {
  let file = directory;
  for (const part of relative.split("/")) {
    file = path.join(file, part);
    if (fs.lstatSync(file).isSymbolicLink()) return null;
  }
  return file;
}

function verify(packet, verdict, directory, coverage) {
  assert(object(verdict) && typeof verdict.reviewer_context_isolated === "boolean"
    && ["pass", "fail"].includes(verdict.status) && Array.isArray(verdict.findings)
    && (verdict.packet_sha256 === undefined || digest(verdict.packet_sha256)), "invalid_verdict");
  const scales = [packet.device_scale_factor, packet.dpr].filter((value) => value !== undefined);
  const dpr = scales.length ? scales[0] : captureDpr;
  assert(Number.isFinite(dpr) && dpr >= 1 && scales.every((value) => value === dpr), "invalid_dpr");
  const reasons = [];
  const add = (code, details = {}) => reasons.push({ code, ...details });
  const images = packet.states.flatMap(stateImages);
  const ids = new Set(images.map(({ crop_id }) => crop_id));
  if (ids.size !== images.length) add("duplicate_image_id");
  if (packet.spec_views !== undefined || packet.spec_cardinality !== undefined) {
    verifyCoverage(packet.states, packet, add);
  }
  if (coverage) verifyCoverage(packet.states, coverage, add);
  if (verdict.schema_version !== 1) add("verdict_schema");
  if (!verdict.reviewer_context_isolated) add("reviewer_context");
  if (verdict.packet_sha256 !== undefined && verdict.packet_sha256 !== packetDigest(packet)) {
    add("packet_digest");
  }
  const proofs = verdict.reviewed_images;
  if (!Array.isArray(proofs) || !proofs.every(proof)) add("image_coverage");
  else {
    const reviewed = new Map(proofs.map(({ image_id, sha256 }) => [image_id, sha256]));
    if (reviewed.size !== images.length || proofs.length !== images.length) add("image_coverage");
    for (const image of images) {
      if (reviewed.get(image.crop_id) !== image.sha256) add("image_proof", { image_id: image.crop_id });
    }
  }

  if (verdict.status !== "pass") add("verdict_status");
  for (const finding of verdict.findings) {
    const severity = typeof finding?.severity === "string" ? finding.severity.toUpperCase() : "";
    if (!["P0", "P1", "P2"].includes(severity)) add("unknown_severity");
    else if (severity !== "P2") add("blocking_finding");
    if (!object(finding) || !ids.has(finding.image_id ?? finding.crop_id)
        || typeof finding.description !== "string" || finding.description.trim().length < 4) {
      add("invalid_finding");
    }
  }

  const inodes = new Set();
  for (const state of packet.states) {
    const view = { state_id: state.state_id, viewport: state.viewport };
    if (state.error !== null) add("state_failed", view);
    if (!state.crops.length) add("missing_crops", view);
    const floor = state.cardinality;
    if (floor && (!floor.passed || floor.observed_count < floor.min_count)) add("cardinality", view);
    for (const key of counts) {
      const threshold = key === "horizontal_overflow_px" ? 1 : 0;
      if (state.physics?.[key] > threshold) add("physics", { ...view, metric: key });
    }
    const viewport = viewportSize(state.viewport);
    for (const image of stateImages(state)) {
      const details = { rel_path: image.rel_path };
      try {
        const file = imageFile(directory, image.rel_path);
        const stat = file ? fs.statSync(file, { bigint: true }) : null;
        if (!stat?.isFile()) {
          add("invalid_image_path", details);
          continue;
        }
        const inode = `${stat.dev}:${stat.ino}`;
        if (inodes.has(inode)) add("duplicate_image_file", details);
        inodes.add(inode);
        const bytes = fs.readFileSync(file);
        if (sha256(bytes) !== image.sha256) add("image_digest", details);
        if (bytes.length < 33 || bytes.subarray(0, 8).toString("hex") !== "89504e470d0a1a0a"
            || bytes.readUInt32BE(8) !== 13 || bytes.toString("ascii", 12, 16) !== "IHDR") {
          add("invalid_png", details);
          continue;
        }
        const isCrop = image !== state.full_shot;
        const rect = isCrop ? image.css_rect : viewport;
        const tolerance = isCrop ? 2 : Number.isInteger(dpr) ? 0 : 1;
        const width = bytes.readUInt32BE(16);
        const height = bytes.readUInt32BE(20);
        if (isCrop && (rect.x + rect.width > viewport.width || rect.y + rect.height > viewport.height)) {
          add("crop_bounds", details);
        }
        if (width !== image.pixel_size.width || height !== image.pixel_size.height
            || Math.abs(width - Math.round(rect.width * dpr)) > tolerance
            || Math.abs(height - Math.round(rect.height * dpr)) > tolerance) {
          add("image_dimensions", details);
        }
      } catch {
        add("image_unreadable", details);
      }
    }
  }
  return reasons;
}

try {
  const [command, ...args] = process.argv.slice(2);
  const flags = options(args, command === "template" ? { "--packet": true }
    : { "--packet": true, "--verdict": true, "--spec": true, "--json": false });
  assert(flags["--packet"] && (command === "template" || (command === "verify" && flags["--verdict"])),
    "invalid_arguments");
  const packet = readJson(flags["--packet"]);
  validatePacket(packet);
  if (command === "template") {
    console.log(JSON.stringify({
      schema_version: 1, reviewer_context_isolated: false, packet_sha256: packetDigest(packet),
      status: "fail", reviewed_images: packet.states.flatMap(stateImages).map(imageProof), findings: [],
    }, null, 2));
  } else {
    const reasons = verify(packet, readJson(flags["--verdict"]),
      fs.realpathSync(path.dirname(path.resolve(flags["--packet"]))),
      flags["--spec"] ? specCoverage(readJson(flags["--spec"])) : undefined);
    console.log(JSON.stringify({ passed: !reasons.length, reasons }, null, flags["--json"] ? 0 : 2));
    process.exitCode = reasons.length ? 1 : 0;
  }
} catch (error) {
  console.log(JSON.stringify({ passed: false, reasons: [{
    code: "malformed_input", detail: error.name === "Error" && /^[a-z_]+$/.test(error.message)
      ? error.message : "invalid_arguments_or_file",
  }] }));
  process.exitCode = 2;
}
