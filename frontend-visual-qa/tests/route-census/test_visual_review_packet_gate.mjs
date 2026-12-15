import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs/promises";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { sha256 } from "../../scripts/visual_review_contract.mjs";

const script = (name) => fileURLToPath(new URL(`../../scripts/visual_review_${name}.mjs`, import.meta.url));
const html = (rows, overflow, broken, faults) => `<!doctype html><style>
body{margin:0;font:16px system-ui} header{height:56px;background:#dde4ee}
.subbar{height:48px;background:#eef0f4} aside{position:fixed;top:104px;bottom:0;width:150px}
main{margin-left:160px} footer{position:fixed;bottom:0;width:100%;background:#ddd;height:32px}
[role=menu]{position:absolute;top:105px;left:170px;background:white;padding:22px;box-shadow:0 4px 10px #bbb}
</style><header>Workspace</header><div role="toolbar" class="subbar">
<button onclick="document.querySelector('[role=menu]').hidden=false">Open</button>
<input aria-label="Filter"></div><aside>Navigation</aside>
<main><h1>Records</h1><ul>${Array.from({ length: rows }, (_, i) => `<li>Record ${i + 1}</li>`).join("")}</ul>
${overflow ? '<div style="width:2000px">Wide content</div>' : ""}
${broken ? '<img src="/missing">' : ""}
${faults ? '<script>console.error("Fixture error"); fetch("/missing"); throw Error("Fixture");</script>' : ""}
<div role="menu" hidden><button>Option</button></div></main><footer>Status</footer>`;

function run(name, args) {
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [script(name), ...args], { timeout: 90000 });
    let stdout = "";
    let stderr = "";
    child.stdout.setEncoding("utf8").on("data", (chunk) => { stdout += chunk; });
    child.stderr.setEncoding("utf8").on("data", (chunk) => { stderr += chunk; });
    child.on("error", reject);
    child.on("close", (code) => resolve({ code, stdout, stderr }));
  });
}

let root, server, good, bad, packet, template, origin;
const json = async (file, value) => fs.writeFile(file, JSON.stringify(value));
const read = async (file) => JSON.parse(await fs.readFile(file, "utf8"));

before(async () => {
  root = await fs.mkdtemp(path.join(os.tmpdir(), "visual-review-"));
  server = http.createServer((req, res) => {
    if (req.url === "/missing") {
      res.writeHead(404).end();
      return;
    }
    res.writeHead(200, { "Content-Type": "text/html" }).end(html(
      req.url === "/toy" ? 2 : 12, req.url === "/wide", req.url === "/broken", req.url === "/faults",
    ));
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  origin = `http://127.0.0.1:${server.address().port}`;
  const cardinality = { selector: "li", min_count: 10, label: "Records" };
  const populated = { id: "populated", label: "<script>author-marker</script>",
    baseUrl: origin, path: "/", cardinality,
    extra_zones: [{ name: "list", selector: "ul", pad: 2 }, { name: "duplicate", selector: "ul", pad: 2 }] };
  const overlay = { ...populated, id: "overlay", url: origin,
    actions: [{ type: "fill", selector: "input", value: "filter" },
      { type: "press", selector: "input", key: "Enter" },
      { type: "click", selector: ".subbar button" },
      { type: "waitForSelector", selector: '[role="menu"]' }, { type: "waitMs", ms: 1 }] };
  const storage = "storage.json";
  await json(path.join(root, storage), { cookies: [], origins: [{
    origin, localStorage: [{ name: "fixture", value: "storage-marker" }],
  }] });
  for (const [name, states] of [
    ["good", [populated, overlay]],
    ["bad", [populated, overlay, ...["toy", "wide", "broken", "faults", "action"].map((id) => ({
      ...populated, id, path: `/${id}`, viewports: ["1280x800"],
      actions: id === "action" ? [{ type: "click", selector: ".absent" }] : [],
    }))]],
  ]) {
    const spec = path.join(root, "matrix.json");
    await json(spec, { schema_version: 1, storage_state: storage, states });
    const out = path.join(root, name);
    const capture = await run("packet", ["--spec", spec, "--out", out]);
    assert.equal(capture.code, 0, capture.stderr);
  }
  good = path.join(root, "good", "review-packet.json");
  bad = path.join(root, "bad", "review-packet.json");
  packet = await read(good);
  const result = await run("gate", ["template", "--packet", good]);
  assert.equal(result.code, 0, result.stdout);
  template = JSON.parse(result.stdout);
});

after(async () => {
  if (server) await new Promise((resolve) => server.close(resolve));
  if (root) await fs.rm(root, { recursive: true, force: true });
});

async function verify(verdict, code, reason, packetFile = good) {
  const { packet_sha256, ...base } = template;
  const verdictFile = path.join(root, "verdict.json");
  await json(verdictFile, { ...base, status: "pass", reviewer_context_isolated: true, ...verdict });
  const result = await run("gate", ["verify", "--packet", packetFile, "--verdict", verdictFile, "--json"]);
  assert.equal(result.code, code, result.stdout + result.stderr);
  const report = JSON.parse(result.stdout);
  assert.equal(report.passed, code === 0);
  if (reason) assert.ok(report.reasons.some(({ code }) => code === reason), result.stdout);
  return report;
}

test("capture default viewports, all semantic zones, and native PNGs", async () => {
  assert.equal(packet.states.length, 4);
  const dir = path.dirname(good);
  const prompt = await fs.readFile(path.join(dir, "blind-critic-prompt.md"), "utf8");
  const gallery = await fs.readFile(path.join(dir, "contact-sheet.html"), "utf8");
  assert.doesNotMatch(prompt, /author-marker|storage-marker|127\.0\.0\.1|<script>/);
  assert.doesNotMatch(JSON.stringify(packet), /storage-marker|127\.0\.0\.1/);
  assert.match(gallery, /&lt;script&gt;author-marker/);
  for (const state of packet.states) {
    assert.equal(state.error, null);
    assert.equal(state.cardinality.observed_count, 12);
    const zones = state.crops.map(({ zone }) => zone);
    for (const zone of ["topbar", "subbar", "sidebar", "primary_band", "footer", "list"]) {
      assert.ok(zones.includes(zone), zone);
    }
    assert.equal(zones.includes("active_overlay"), state.state_id === "overlay");
    assert.ok(!zones.includes("duplicate"));
    for (const image of [state.full_shot, ...state.crops]) {
      const bytes = await fs.readFile(path.join(dir, image.rel_path));
      const [width, height] = state.viewport.split("x").map(Number);
      const rect = image.css_rect ?? { width, height };
      assert.equal(bytes.readUInt32BE(16), rect.width * 2);
      assert.equal(bytes.readUInt32BE(20), rect.height * 2);
      assert.equal(sha256(bytes), image.sha256);
      assert.ok(prompt.includes(`${image.rel_path} | ${image.crop_id} | ${image.sha256}`));
      assert.ok(gallery.includes(`href="${image.rel_path}"`));
    }
  }
});

test("quick capture accepts explicit viewport list", async () => {
  const out = path.join(root, "quick");
  const result = await run("packet", ["--url", origin, "--viewports", "800x600", "--out", out]);
  assert.equal(result.code, 0, result.stderr);
  const { states } = await read(path.join(out, "review-packet.json"));
  assert.deepEqual(states.map(({ viewport, error }) => [viewport, error]), [["800x600", null]]);
});

test("complete proof and packet digest each pass", async () => {
  await verify({}, 0);
  await verify({ packet_sha256: template.packet_sha256, reviewed_crops: undefined }, 0);
});

test("missing, duplicated, stale crop proof and stale packet digest block", async () => {
  const [first, ...rest] = template.reviewed_crops;
  await verify({ reviewed_crops: rest }, 1, "crop_coverage");
  await verify({ reviewed_crops: [rest[0], ...rest] }, 1, "crop_coverage");
  await verify({ reviewed_crops: [{ ...first, sha256: "0".repeat(64) }, ...rest] }, 1, "crop_proof");
  await verify({ packet_sha256: "0".repeat(64) }, 1, "packet_digest");
  await verify({ reviewed_crops: rest, packet_sha256: template.packet_sha256 }, 1, "crop_coverage");
});

test("live byte drift and missing files block for crops and full views", async () => {
  for (const image of [packet.states[0].crops[0], packet.states[0].full_shot]) {
    const file = path.join(path.dirname(good), image.rel_path);
    const original = await fs.readFile(file);
    const modified = Buffer.from(original);
    modified[modified.length - 1] ^= 1;
    try {
      await fs.writeFile(file, modified);
      await verify({}, 1, "image_digest");
      await fs.unlink(file);
      await verify({}, 1, "image_unreadable");
    } finally {
      await fs.writeFile(file, original);
    }
  }
});

test("review isolation, status and severity are fail-closed", async () => {
  await verify({ reviewer_context_isolated: false }, 1, "reviewer_context");
  await verify({ status: "fail" }, 1, "verdict_status");
  for (const severity of ["P0", "p1"]) await verify({ findings: [{ severity }] }, 1, "blocking_finding");
  await verify({ findings: [{ severity: "P3" }] }, 1, "unknown_severity");
  await verify({ findings: [{ severity: "p2" }] }, 0);
  await verify({ findings: null }, 2, "malformed_input");
  await verify({ schema_version: 2 }, 1, "verdict_schema");
});

test("capture failures, cardinality and browser physics block independently of the verdict", async () => {
  const { states } = await read(bad);
  const state = (id) => states.find(({ state_id }) => state_id === id);
  assert.equal(state("toy").cardinality.observed_count, 2);
  assert.equal(state("toy").cardinality.min_count, 10);
  assert.equal(state("toy").error, "cardinality");
  assert.equal(state("action").error, "actions");
  assert.ok(state("wide").physics.horizontal_overflow_px > 1);
  assert.equal(state("broken").physics.broken_images, 1);
  assert.ok(state("faults").physics.failed_requests >= 1);
  assert.ok(state("faults").physics.console_errors >= 1);
  assert.equal(state("faults").physics.page_errors, 1);
  const result = await run("gate", ["template", "--packet", bad]);
  assert.equal(result.code, 0, result.stdout);
  const report = await verify({ ...JSON.parse(result.stdout), status: "pass",
    reviewer_context_isolated: true }, 1, "cardinality", bad);
  assert.deepEqual(new Set(report.reasons.filter(({ code }) => code === "physics").map(({ metric }) => metric)),
    new Set(["horizontal_overflow_px", "broken_images", "console_errors", "page_errors", "failed_requests"]));
  assert.ok(report.reasons.some(({ code, state_id }) => code === "state_failed" && state_id === "action"));
});
