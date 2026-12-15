#!/usr/bin/env node
import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { resolveBrowserPath } from "./browser_runtime.mjs";
import { readJson, sha256, options, specCoverage, defaultViewports, captureDpr } from "./visual_review_contract.mjs";
import { inspectViewport } from "./visual_review_zones.mjs";

const actions = new Set(["click", "fill", "press", "waitForSelector", "waitMs"]);
const text = (value) => typeof value === "string" && value.trim().length > 0;
const integer = (value) => Number.isSafeInteger(value) && value >= 0;

function readSpec(flags) {
  const file = flags["--spec"];
  const spec = file ? readJson(file) : { schema_version: 1, states: [{
    id: "page", label: "Page", url: flags["--url"], viewports: flags["--viewports"]?.split(","),
  }] };
  if (spec.schema_version !== 1 || !Array.isArray(spec.states) || !spec.states.length
      || (spec.storage_state !== undefined && !text(spec.storage_state))) throw new Error("Invalid matrix");
  const ids = new Set();
  const states = spec.states.map((state) => {
    const { id, label, cardinality, actions: steps = [], extra_zones = [], viewports = defaultViewports } = state;
    const url = new URL(state.url ?? state.path, state.baseUrl ?? spec.baseUrl);
    if (!text(id) || !text(label) || ids.has(id) || !["http:", "https:"].includes(url.protocol)
        || !Array.isArray(viewports) || !viewports.length || new Set(viewports).size !== viewports.length
        || !viewports.every((item) => typeof item === "string" && /^[1-9]\d{0,3}x[1-9]\d{0,3}$/.test(item))
        || !Array.isArray(steps) || !steps.every((step) => step && actions.has(step.type)
          && (step.type === "waitMs" ? integer(step.ms) && step.ms <= 30000 : text(step.selector))
          && (step.type !== "fill" || typeof step.value === "string")
          && (step.type !== "press" || text(step.key)))
        || !Array.isArray(extra_zones) || !extra_zones.every((zone) =>
          zone && text(zone.name) && text(zone.selector) && integer(zone.pad ?? 0))
        || (cardinality !== undefined && !(cardinality && text(cardinality.selector)
          && text(cardinality.label) && integer(cardinality.min_count)))) throw new Error("Invalid matrix state");
    ids.add(id);
    return { id, label, url: url.href, cardinality, steps, extra_zones, viewports };
  });
  const storageState = spec.storage_state
    ? path.resolve(path.dirname(path.resolve(file)), spec.storage_state) : undefined;
  return { states, storageState, coverage: file ? specCoverage(spec) : {} };
}

async function perform(page, step) {
  if (step.type === "waitMs") return page.waitForTimeout(step.ms);
  const locator = page.locator(step.selector);
  switch (step.type) {
    case "click": return locator.click();
    case "fill": return locator.fill(step.value);
    case "press": return locator.press(step.key);
    case "waitForSelector": return locator.waitFor({ state: "visible" });
  }
}

async function capture(browser, state, viewport, index, out, storageState) {
  const [width, height] = viewport.split("x").map(Number);
  const result = { state_id: state.id, label: state.label, viewport, error: null,
    cardinality: null, physics: null, full_shot: null, crops: [] };
  const telemetry = { console_errors: 0, page_errors: 0, failed_requests: 0 };
  let context;
  try {
    result.error = "context";
    context = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: captureDpr, storageState });
    const page = await context.newPage();
    page.setDefaultTimeout(10000);
    page.on("console", (message) => { if (message.type() === "error") telemetry.console_errors++; });
    page.on("pageerror", () => telemetry.page_errors++);
    page.on("response", (response) => { if (response.status() >= 400) telemetry.failed_requests++; });
    page.on("requestfailed", () => telemetry.failed_requests++);
    result.error = "navigation";
    await page.goto(state.url, { waitUntil: "load", timeout: 30000 });
    result.error = "actions";
    for (const step of state.steps) await perform(page, step);
    result.error = "inspection";
    await page.evaluate(() => document.fonts.ready.then(() => undefined));
    const observed = await page.evaluate(inspectViewport, {
      cardinality: state.cardinality, extra_zones: state.extra_zones,
    });
    result.cardinality = observed.cardinality;
    let sequence = 0;
    async function screenshot(css_rect) {
      const crop_id = `view-${index}-${++sequence}`;
      const rel_path = `images/${crop_id}.png`;
      const bytes = await page.screenshot({ fullPage: false, scale: "device", clip: css_rect });
      const pixel_size = { width: bytes.readUInt32BE(16), height: bytes.readUInt32BE(20) };
      const expected = css_rect ?? { width, height };
      if (pixel_size.width !== expected.width * captureDpr || pixel_size.height !== expected.height * captureDpr) {
        throw new Error("Unexpected PNG dimensions");
      }
      await fs.writeFile(path.join(out, rel_path), bytes, { flag: "wx" });
      return { crop_id: css_rect ? `${crop_id}-${result.full_shot.sha256}` : crop_id,
        rel_path, pixel_size, sha256: sha256(bytes) };
    }
    result.error = "capture";
    result.full_shot = await screenshot();
    for (const { zone, css_rect } of observed.zones) {
      result.crops.push({ ...await screenshot(css_rect), state_id: state.id, viewport, zone, css_rect });
    }
    if (!result.crops.length) throw new Error("No visible zones");
    result.physics = { ...observed.physics, ...telemetry };
    result.error = result.cardinality?.passed === false ? "cardinality" : null;
  } catch {
    // Keep browser errors, URLs, selectors, and storage contents out of the packet.
  } finally {
    await context?.close();
  }
  return result;
}

const escapeHtml = (value) => String(value).replace(/[&<>"']/g, (char) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
const images = (state) => [state.full_shot, ...state.crops].filter(Boolean);

const imageProof = ({ rel_path, crop_id, sha256 }) => `- ${rel_path} | ${crop_id} | ${sha256}`;

async function writePacket(out, states, coverage) {
  const prompt = [
    "# Blind visual critique",
    "Inspect every PNG at native resolution. Use only these images. Be adversarial about visible defects and cite their crop IDs.",
    "- Chrome & Spatial Rhythm: detect cramped or wasted space and alignment drift.",
    "- Control Family Coherence: detect conflicting sizing, spacing, and control treatment.",
    "- Surface & Edge Craft: detect stray seams, outlines, shadows, and clipped edges.",
    "- Visual Hierarchy & Noise: detect competing emphasis and redundant visual signals.",
    "- State & Overlay Polish: detect awkward anchoring, obscured controls, and incomplete states.",
    "- Data Density & Readability: detect illegible text, inefficient density, and weak scanning structure.",
    'Return only blind-critique-verdict.json: {"schema_version":1,"reviewer_context_isolated":true,"status":"pass|fail","reviewed_images":[{"image_id":"<image ID>","sha256":"<SHA-256>"}],"findings":[{"severity":"P0|P1|P2","image_id":"<image ID>","description":"<observable defect>"}]}.',
    "Echo the ID and SHA-256 of every full view and zone crop. Give each finding a description of at least four characters. Set isolation true only when you received only this brief and the PNGs. Fail for P0 (blocking) or P1 (major) defects. Use P2 for advisory findings.",
    "", "## Full views",
    ...states.flatMap(({ full_shot }) => full_shot ? [imageProof(full_shot)] : []),
    "", "## Zone crops",
    ...states.flatMap(({ crops }) => crops.map(imageProof)),
  ].join("\n");
  const gallery = states.map((state) =>
    `<section><h2>${escapeHtml(state.label)} · ${state.viewport}</h2><div class="row">${images(state)
      .map(({ rel_path, zone = "Full viewport" }) => `<figure><a href="${rel_path}"><img src="${rel_path}" alt="${escapeHtml(zone)}"></a><figcaption>${escapeHtml(zone)}</figcaption></figure>`).join("")}</div></section>`).join("");
  await fs.writeFile(path.join(out, "blind-critic-prompt.md"), prompt + "\n", { flag: "wx" });
  await fs.writeFile(path.join(out, "contact-sheet.html"), `<!doctype html><html lang="en"><meta charset="utf-8"><title>Visual review contact sheet</title><style>body{font:16px system-ui;margin:24px}.row{display:flex;flex-wrap:wrap;gap:16px}figure{margin:0}img{display:block;max-width:360px;max-height:280px}</style><h1>Visual review contact sheet</h1>${gallery}</html>\n`, { flag: "wx" });
  const summary = { views: states.length, failed_views: states.filter((state) => state.error).length,
    crops: states.flatMap((state) => state.crops).length };
  await fs.writeFile(path.join(out, "review-packet.json"), JSON.stringify({
    schema_version: 1, device_scale_factor: captureDpr, generated_at: new Date().toISOString(), ...coverage, states, summary,
  }, null, 2) + "\n", { flag: "wx" });
}

async function main() {
  const flags = options(process.argv.slice(2), { "--spec": true, "--url": true, "--out": true, "--viewports": true });
  const out = flags["--out"];
  if (!out || Boolean(flags["--spec"]) === Boolean(flags["--url"])
      || (flags["--spec"] && flags["--viewports"])) throw new Error("Invalid capture arguments");
  const { states, storageState, coverage } = readSpec(flags);
  const require = createRequire(path.join(process.cwd(), "package.json"));
  const { chromium } = require("playwright");
  await fs.mkdir(out, { recursive: true });
  if ((await fs.readdir(out)).length) throw new Error("Use an empty output directory");
  await fs.mkdir(path.join(out, "images"));
  const browser = await chromium.launch({ executablePath: resolveBrowserPath() ?? undefined });
  const results = [];
  try {
    for (const state of states) {
      for (const viewport of state.viewports) {
        results.push(await capture(browser, state, viewport, results.length + 1, out, storageState));
      }
    }
  } finally {
    await browser.close();
  }
  await writePacket(out, results, coverage);
}

main().catch(() => {
  console.error("Capture could not complete. Check arguments, matrix, output directory, and Playwright setup.");
  process.exitCode = 2;
});
