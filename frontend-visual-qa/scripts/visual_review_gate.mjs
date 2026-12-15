#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";
import { counts, cropProof, digestPattern, options, packetDigest, readJson, sha256 } from "./visual_review_contract.mjs";

const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const text = (value) => typeof value === "string" && value.length > 0;
const count = (value) => Number.isSafeInteger(value) && value >= 0;
const digest = (value) => typeof value === "string" && digestPattern.test(value);
const proof = (value) => object(value) && text(value.crop_id) && digest(value.sha256);

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

function validatePacket(packet) {
  assert(object(packet) && packet.schema_version === 1 && Array.isArray(packet.states)
    && packet.states.length, "invalid_packet");
  const ids = new Set();
  const files = new Set();
  const views = new Set();
  for (const state of packet.states) {
    assert(object(state) && text(state.state_id) && text(state.viewport)
      && (state.error === null || text(state.error)) && Array.isArray(state.crops), "invalid_state");
    const view = JSON.stringify([state.state_id, state.viewport]);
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
      assert(proof(crop) && crop.state_id === state.state_id && crop.viewport === state.viewport
        && text(crop.zone) && object(crop.css_rect)
        && ["x", "y", "width", "height"].every((key) => count(crop.css_rect[key]))
        && crop.css_rect.width > 0 && crop.css_rect.height > 0
        && crop.pixel_size?.width === 2 * crop.css_rect.width
        && crop.pixel_size?.height === 2 * crop.css_rect.height, "invalid_crop");
    }
    for (const image of [state.full_shot, ...state.crops].filter((item) => item !== null)) {
      assert(object(image) && digest(image.sha256) && text(image.rel_path)
        && /^[\w-]+(?:\/[\w-]+)*\.png$/.test(image.rel_path)
        && !files.has(image.rel_path), "invalid_image");
      files.add(image.rel_path);
    }
    for (const crop of state.crops) {
      assert(!ids.has(crop.crop_id), "duplicate_crop_id");
      ids.add(crop.crop_id);
    }
  }
}

function verify(packet, verdict, directory) {
  assert(object(verdict) && typeof verdict.reviewer_context_isolated === "boolean"
    && ["pass", "fail"].includes(verdict.status) && Array.isArray(verdict.findings)
    && verdict.findings.every((item) => object(item) && text(item.severity))
    && (verdict.packet_sha256 === undefined || digest(verdict.packet_sha256))
    && (verdict.reviewed_crops === undefined || (Array.isArray(verdict.reviewed_crops)
      && verdict.reviewed_crops.every(proof))), "invalid_verdict");
  const reasons = [];
  const add = (code, details = {}) => reasons.push({ code, ...details });
  const crops = packet.states.flatMap((state) => state.crops);
  if (verdict.schema_version !== 1) add("verdict_schema");
  if (!verdict.reviewer_context_isolated) add("reviewer_context");
  if (verdict.packet_sha256 !== undefined && verdict.packet_sha256 !== packetDigest(packet)) {
    add("packet_digest");
  }
  if (verdict.reviewed_crops !== undefined) {
    const reviewed = new Map(verdict.reviewed_crops.map(({ crop_id, sha256 }) => [crop_id, sha256]));
    if (reviewed.size !== crops.length || verdict.reviewed_crops.length !== crops.length) {
      add("crop_coverage");
    }
    for (const crop of crops) {
      if (reviewed.get(crop.crop_id) !== crop.sha256) add("crop_proof", { crop_id: crop.crop_id });
    }
  } else if (verdict.packet_sha256 === undefined) add("missing_review_proof");

  if (verdict.status !== "pass") add("verdict_status");
  for (const finding of verdict.findings) {
    const severity = finding.severity.toUpperCase();
    if (severity !== "P2") add(["P0", "P1"].includes(severity) ? "blocking_finding" : "unknown_severity");
  }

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
    for (const image of [state.full_shot, ...state.crops].filter(Boolean)) {
      const file = path.join(directory, image.rel_path);
      const details = { rel_path: image.rel_path };
      try {
        const real = fs.realpathSync(file);
        if (!real.startsWith(directory + path.sep) || !fs.statSync(real).isFile()) {
          add("invalid_image_path", details);
        } else {
          const bytes = fs.readFileSync(real);
          if (sha256(bytes) !== image.sha256 || bytes.subarray(0, 8).toString("hex") !== "89504e470d0a1a0a") {
            add("image_digest", details);
          }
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
    : { "--packet": true, "--verdict": true, "--json": false });
  assert(flags["--packet"] && (command === "template" || (command === "verify" && flags["--verdict"])),
    "invalid_arguments");
  const packet = readJson(flags["--packet"]);
  validatePacket(packet);
  if (command === "template") {
    console.log(JSON.stringify({
      schema_version: 1, reviewer_context_isolated: false, packet_sha256: packetDigest(packet),
      status: "fail", reviewed_crops: cropProof(packet.states.flatMap((state) => state.crops)), findings: [],
    }, null, 2));
  } else {
    const reasons = verify(packet, readJson(flags["--verdict"]),
      fs.realpathSync(path.dirname(path.resolve(flags["--packet"]))));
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
