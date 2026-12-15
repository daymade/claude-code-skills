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
export const cropProof = (crops) => crops.map(({ crop_id, sha256 }) => ({ crop_id, sha256 }));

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
