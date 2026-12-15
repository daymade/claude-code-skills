import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";

export const sha256 = (bytes) => createHash("sha256").update(bytes).digest("hex");
export const readJson = (file) => JSON.parse(readFileSync(file, "utf8"));
export const digestPattern = /^[a-f0-9]{64}$/;
export const counts = ["horizontal_overflow_px", "broken_images", "console_errors",
  "page_errors", "failed_requests", "clipped_controls"];

function canonical(value) {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value && typeof value === "object") {
    return `{${Object.keys(value).sort().map((key) =>
      `${JSON.stringify(key)}:${canonical(value[key])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

export const packetDigest = (packet) => sha256(canonical(packet));
export const defaultViewports = ["1440x900", "1280x800"];
export const captureDpr = 2;

export function viewportSize(viewport) {
  let size = viewport;
  if (typeof viewport === "string" && /^[1-9]\d*x[1-9]\d*$/.test(viewport)) {
    const [width, height] = viewport.split("x").map(Number);
    size = { width, height };
  }
  if (size && [size.width, size.height].every((value) => Number.isSafeInteger(value) && value > 0)) {
    return { width: size.width, height: size.height };
  }
  return null;
}

export const viewKey = (stateId, viewport) => JSON.stringify([stateId, viewportSize(viewport)]);
export const stateImages = (state) => [state.full_shot, ...state.crops].filter(Boolean);
export const imageProof = ({ crop_id, sha256 }) => ({ image_id: crop_id, sha256 });

export function specCoverage(spec) {
  if (spec?.schema_version !== 1 || !Array.isArray(spec.states) || !spec.states.length) {
    throw new Error("invalid_spec");
  }
  const ids = new Set();
  const spec_views = [];
  const spec_cardinality = [];
  for (const state of spec.states) {
    const { id, viewports = defaultViewports, cardinality } = state ?? {};
    if (typeof id !== "string" || !id.trim() || ids.has(id) || !Array.isArray(viewports)
        || !viewports.length || new Set(viewports.map((view) => viewKey(id, view))).size !== viewports.length
        || !viewports.every(viewportSize)) {
      throw new Error("invalid_spec");
    }
    ids.add(id);
    for (const viewport of viewports) spec_views.push({ state_id: id, viewport });
    if (cardinality !== undefined) {
      if (typeof cardinality?.selector !== "string" || !cardinality.selector.trim()
          || !Number.isSafeInteger(cardinality.min_count) || cardinality.min_count < 0) {
        throw new Error("invalid_spec");
      }
      spec_cardinality.push({ state_id: id, selector: cardinality.selector, min_count: cardinality.min_count });
    }
  }
  return { spec_views, spec_cardinality };
}

export function options(args, config) {
  const result = {};
  while (args.length) {
    const flag = args.shift();
    if (!Object.hasOwn(config, flag) || Object.hasOwn(result, flag)) {
      throw new Error("Unknown or repeated option");
    }
    result[flag] = config[flag] ? args.shift() : true;
    if (!result[flag] || String(result[flag]).startsWith("--")) throw new Error("Missing option value");
  }
  return result;
}
