import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs/promises";
import http from "node:http";
import { createRequire } from "node:module";
import { deflateSync } from "node:zlib";
import os from "node:os";
import path from "node:path";
import { after, before, describe, test } from "node:test";
import { fileURLToPath } from "node:url";
import { sha256 } from "../../scripts/visual_review_contract.mjs";

const script = (name) => fileURLToPath(new URL(`../../scripts/visual_review_${name}.mjs`, import.meta.url));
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

function pngChunk(type, data) {
  const payload = Buffer.concat([Buffer.from(type, "ascii"), data]);
  const chunk = Buffer.alloc(payload.length + 8);
  chunk.writeUInt32BE(data.length, 0);
  payload.copy(chunk, 4);
  let crc = 0xffffffff;
  for (const byte of payload) {
    crc ^= byte;
    for (let bit = 0; bit < 8; bit++) {
      crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
    }
  }
  chunk.writeUInt32BE((crc ^ 0xffffffff) >>> 0, chunk.length - 4);
  return chunk;
}

async function fixtureImage(dir, crop_id, width, height) {
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width, 0);
  header.writeUInt32BE(height, 4);
  header[8] = 8;
  // An unfiltered grayscale image with one filter byte per row.
  const pixels = Buffer.alloc(height * (width + 1));
  const bytes = Buffer.concat([
    Buffer.from("89504e470d0a1a0a", "hex"),
    pngChunk("IHDR", header),
    pngChunk("IDAT", deflateSync(pixels)),
    pngChunk("IEND", Buffer.alloc(0)),
  ]);
  const rel_path = `images/${crop_id}.png`;
  await fs.writeFile(path.join(dir, rel_path), bytes);
  return { crop_id, rel_path, sha256: sha256(bytes), pixel_size: { width, height } };
}

let root, good, packet, template, goodSpec;
const json = async (file, value) => fs.writeFile(file, JSON.stringify(value));
const read = async (file) => JSON.parse(await fs.readFile(file, "utf8"));

before(async () => {
  root = await fs.mkdtemp(path.join(os.tmpdir(), "visual-review-"));
  const dir = path.join(root, "gate");
  await fs.mkdir(path.join(dir, "images"), { recursive: true });
  good = path.join(dir, "review-packet.json");
  goodSpec = path.join(root, "gate-matrix.json");
  const cardinality = { selector: "li", min_count: 10, label: "Records" };
  const spec = { schema_version: 1, states: ["populated", "overlay"].map((id) => ({
    id, viewports: ["800x600", "640x480"], cardinality,
  })) };
  const states = [];
  for (const { id, viewports } of spec.states) {
    for (const viewport of viewports) {
      const [width, height] = viewport.split("x").map(Number);
      const prefix = `${id}-${viewport}`;
      states.push({
        state_id: id, viewport, error: null,
        cardinality: { ...cardinality, observed_count: 12, passed: true },
        physics: { horizontal_overflow_px: 0, broken_images: 0, console_errors: 0,
          page_errors: 0, failed_requests: 0, clipped_controls: 0 },
        full_shot: await fixtureImage(dir, `${prefix}-full`, width * 2, height * 2),
        crops: [{ ...await fixtureImage(dir, `${prefix}-crop`, 16, 16),
          state_id: id, viewport, zone: "topbar", css_rect: { x: 0, y: 0, width: 8, height: 8 } }],
      });
    }
  }
  packet = {
    schema_version: 1, device_scale_factor: 2, states,
    spec_views: states.map(({ state_id, viewport }) => ({ state_id, viewport })),
    spec_cardinality: spec.states.map(({ id }) => ({ state_id: id, ...cardinality })),
  };
  await json(good, packet);
  await json(goodSpec, spec);
  const result = await run("gate", ["template", "--packet", good]);
  assert.equal(result.code, 0, result.stdout);
  template = JSON.parse(result.stdout);
});

after(async () => {
  if (root) await fs.rm(root, { recursive: true, force: true });
});

async function verify(verdict, code, reason, packetFile = good, spec) {
  const { packet_sha256, ...base } = template;
  const verdictFile = path.join(root, "verdict.json");
  await json(verdictFile, { ...base, status: "pass", reviewer_context_isolated: true, ...verdict });
  const result = await run("gate", ["verify", "--packet", packetFile, "--verdict", verdictFile, "--json", ...(spec ? ["--spec", spec] : [])]);
  assert.equal(result.code, code, result.stdout + result.stderr);
  const report = JSON.parse(result.stdout);
  assert.equal(report.passed, code === 0);
  if (reason) assert.ok(report.reasons.some(({ code }) => code === reason), result.stdout);
  return report;
}

test("full viewport geometry rejects a smaller PNG even with matching proof and a DPR override", async () => {
  const small = await fixtureImage(path.dirname(good), "substituted-full", 1280, 960);
  await verifyModified(({ states }) => {
    states[0].crops[0].css_rect.x = 800;
  }, "crop_bounds");

  const replaceFullView = ({ states }) => {
    states[0].full_shot = small;
  };
  await verifyModified(replaceFullView, "image_dimensions");
  for (const key of ["dpr", "device_scale_factor"]) {
    await verifyModified((altered) => {
      replaceFullView(altered);
      const [state] = altered.states;
      altered.states = [state];
      altered.spec_views = altered.spec_views.slice(0, 1);
      altered.spec_cardinality = altered.spec_cardinality.slice(0, 1);
      // At the false scale, both the full image and crop dimensions line up.
      state.crops[0].css_rect.width = 10;
      state.crops[0].css_rect.height = 10;
      delete altered.device_scale_factor;
      altered[key] = 1.6;
    }, "invalid_dpr");
  }
});

test("complete image proof passes with or without an additional packet digest", async () => {
  await verify({}, 0);
  await verify({ packet_sha256: template.packet_sha256 }, 0, undefined, good, goodSpec);
  await verify({ packet_sha256: template.packet_sha256, reviewed_images: undefined }, 1, "image_coverage");
});

test("missing, duplicated, stale crop proof and stale packet digest block", async () => {
  const [first, ...rest] = template.reviewed_images;
  assert.equal(first.image_id, packet.states[0].full_shot.crop_id);
  assert.equal(first.sha256, packet.states[0].full_shot.sha256);
  const missingCrop = template.reviewed_images.filter(({ image_id }) => image_id !== packet.states[0].crops[0].crop_id);
  await verify({ reviewed_images: missingCrop }, 1, "image_coverage");
  await verify({ reviewed_images: rest }, 1, "image_coverage");
  await verify({ reviewed_images: [rest[0], ...rest] }, 1, "image_coverage");
  await verify({ reviewed_images: [{ ...first, sha256: "0".repeat(64) }, ...rest] }, 1, "image_proof");
  await verify({ packet_sha256: "0".repeat(64) }, 1, "packet_digest");
  await verify({ reviewed_images: rest, packet_sha256: template.packet_sha256 }, 1, "image_coverage");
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
  const finding = { image_id: template.reviewed_images[0].image_id, description: "Uneven spacing" };
  for (const severity of ["P0", "p1"]) await verify({ findings: [{ ...finding, severity }] }, 1, "blocking_finding");
  await verify({ findings: [{ ...finding, severity: "P3" }] }, 1, "unknown_severity");
  await verify({ findings: [{ ...finding, severity: "p2" }] }, 0);
  for (const incomplete of [{ severity: "P2" }, { ...finding, image_id: "unknown", severity: "P2" },
    { ...finding, description: "  no  ", severity: "P2" }]) {
    await verify({ findings: [incomplete] }, 1, "invalid_finding");
  }
  await verify({ findings: null }, 2, "malformed_input");
  await verify({ schema_version: 2 }, 1, "verdict_schema");
});

test("capture failures, cardinality and physics block independently of the verdict", async () => {
  await verifyModified(({ states }) => { states[0].error = "actions"; }, "state_failed");
  await verifyModified(({ states }) => { states[0].cardinality.observed_count = 2; }, "cardinality");
  for (const metric of ["horizontal_overflow_px", "broken_images", "console_errors", "page_errors", "failed_requests"]) {
    const report = await verifyModified(({ states }) => { states[0].physics[metric] = 2; }, "physics");
    assert.ok(report.reasons.some((reason) => reason.code === "physics" && reason.metric === metric));
  }
});

async function verifyModified(modify, reason, spec) {
  const altered = structuredClone(packet);
  modify(altered);
  const file = path.join(path.dirname(good), "altered.json");
  await json(file, altered);
  const reviewed_images = altered.states.flatMap((state) => [state.full_shot, ...state.crops])
    .map(({ crop_id, sha256 }) => ({ image_id: crop_id, sha256 }));
  return verify({ reviewed_images }, 1, reason, file, spec);
}

test("embedded and external matrix each bind every viewport and floor", async () => {
  assert.equal(packet.spec_views.length, 4);
  assert.equal(packet.spec_cardinality[0].selector, "li");
  for (const mutation of [
    [({ states }) => states.pop(), "missing_spec_view"],
    [({ states }) => { states[0].cardinality = null; }, "spec_cardinality"],
    [({ states }) => { states[0].cardinality.selector = "ul"; }, "spec_cardinality"],
    [({ states }) => { states[0].cardinality.min_count--; }, "spec_cardinality"],
  ]) {
    const [modify, reason] = mutation;
    await verifyModified(modify, reason);
    await verifyModified((altered) => {
      delete altered.spec_views;
      delete altered.spec_cardinality;
      modify(altered);
    }, reason, goodSpec);
  }
});

test("PNG geometry and image IDs are verified independently of verdict coverage", async () => {
  await verifyModified(({ states }) => { states[0].full_shot.pixel_size.width++; }, "image_dimensions");
  await verifyModified(({ states }) => {
    states[0].full_shot.crop_id = states[0].crops[0].crop_id;
  }, "duplicate_image_id");
});

test("symlinked images, symlinked directories and hardlinked aliases block", async () => {
  const [state] = packet.states;
  const dir = path.dirname(good);
  const source = path.join(dir, state.crops[0].rel_path);
  for (const [method, reason] of [["symlink", "invalid_image_path"], ["link", "duplicate_image_file"]]) {
    const relative = `images/${method}.png`;
    const target = path.join(dir, relative);
    await fs[method](source, target);
    try {
      await verifyModified(({ states }) => {
        states[0].full_shot = { ...states[0].crops[0], crop_id: state.full_shot.crop_id, rel_path: relative };
      }, reason);
    } finally {
      await fs.unlink(target);
    }
  }
  await fs.symlink(path.join(dir, "images"), path.join(dir, "alias"));
  try {
    await verifyModified(({ states }) => {
      states[0].full_shot.rel_path = `alias/${path.basename(state.full_shot.rel_path)}`;
    }, "invalid_image_path");
  } finally {
    await fs.unlink(path.join(dir, "alias"));
  }
});

const html = (rows, overflow, broken, faults, density) => `<!doctype html><style>
body{margin:0;font:16px system-ui} header{height:56px;background:#dde4ee}
.subbar{height:48px;background:#eef0f4} aside{position:fixed;top:104px;bottom:0;width:150px}
main{margin-left:160px} footer{position:fixed;bottom:0;width:100%;background:#ddd;height:32px}
[role=menu]{position:absolute;top:105px;left:170px;background:white;padding:22px;box-shadow:0 4px 10px #bbb}
</style><header>Workspace</header><div role="toolbar" class="subbar">
<button onclick="document.querySelector('[role=menu]').hidden=false">Open</button>
<input aria-label="Filter"></div><aside>Navigation</aside>
<main><h1>Records</h1>
${density ? '<span class="density" style="display:block;width:0;height:0"></span><span class="density" style="display:block;margin-top:950px">Record</span><span class="below">Second record</span><span class="density" style="opacity:0">Invisible</span><span class="density" style="visibility:hidden">Hidden</span><span class="density" style="display:none">None</span>' : ""}
<ul>${Array.from({ length: rows }, (_, i) => `<li>Record ${i + 1}</li>`).join("")}</ul>
${overflow ? '<div style="width:2000px">Wide content</div>' : ""}
${broken ? '<img src="/missing">' : ""}
${faults ? '<script>console.error("Fixture error"); fetch("/missing"); throw Error("Fixture");</script>' : ""}
<div role="menu" hidden><button>Option</button></div></main><footer>Status</footer>`;

function projectHasPlaywright() {
  const require = createRequire(path.join(process.cwd(), "package.json"));
  for (const name of ["playwright", "@playwright/test", "playwright-core"]) {
    try {
      if (require(name)?.chromium) return true;
    } catch { /* try the next installed layout */ }
  }
  return false;
}

describe("Chromium packet capture", () => {
  const hasPlaywright = projectHasPlaywright();
  let root, server, good, bad, packet, origin;

  function browserTest(name, runTest) {
    test(name, async (t) => {
      if (!hasPlaywright) {
        return t.skip("Run from the audited project that supplies Playwright; browser behavior is unverified here.");
      }
      await runTest();
    });
  }

  before(async () => {
    if (!hasPlaywright) return;
    root = await fs.mkdtemp(path.join(os.tmpdir(), "visual-review-browser-"));
    server = http.createServer((req, res) => {
      if (req.url === "/missing") {
        res.writeHead(404).end();
        return;
      }
      res.writeHead(200, { "Content-Type": "text/html" }).end(html(
        req.url === "/toy" ? 2 : 12, req.url === "/wide", req.url === "/broken", req.url === "/faults", req.url === "/density",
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
      ["bad", [populated, overlay, ...[".density", ".density,.below"].map((selector, index) => ({
        ...populated, id: `density-${index}`, path: "/density", viewports: ["1280x800"], extra_zones: [],
        cardinality: { selector, min_count: 2, label: "Density" },
      })), ...["toy", "wide", "broken", "faults", "action"].map((id) => ({
        ...populated, id, path: `/${id}`, viewports: ["1280x800"],
        actions: id === "action" ? [{ type: "click", selector: ".absent" }] : [],
      }))]],
    ]) {
      const spec = path.join(root, `${name}-matrix.json`);
      await json(spec, { schema_version: 1, storage_state: storage, states });
      const out = path.join(root, name);
      const capture = await run("packet", ["--spec", spec, "--out", out]);
      assert.equal(capture.code, 0, capture.stderr);
    }
    good = path.join(root, "good", "review-packet.json");
    bad = path.join(root, "bad", "review-packet.json");
    packet = await read(good);
  });

  after(async () => {
    if (server) await new Promise((resolve) => server.close(resolve));
    if (root) await fs.rm(root, { recursive: true, force: true });
  });

  browserTest("capture default viewports, all semantic zones, and native PNGs", async () => {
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

  browserTest("capture explicit viewport sizes at DPR 2", async () => {
    const out = path.join(root, "quick");
    const result = await run("packet", ["--url", origin, "--viewports", "800x600,640x480", "--out", out]);
    assert.equal(result.code, 0, result.stderr);
    const file = path.join(out, "review-packet.json");
    const captured = await read(file);
    assert.equal(captured.device_scale_factor, 2);
    assert.deepEqual(captured.states.map(({ viewport, error }) => [viewport, error]),
      [["800x600", null], ["640x480", null]]);
    assert.deepEqual(captured.states.map((state) => state.full_shot.pixel_size),
      [{ width: 1600, height: 1200 }, { width: 1280, height: 960 }]);
  });

  browserTest("capture failures, cardinality and browser physics are recorded", async () => {
    const { states } = await read(bad);
    const state = (id) => states.find(({ state_id }) => state_id === id);
    assert.equal(state("toy").cardinality.observed_count, 2);
    assert.equal(state("toy").cardinality.min_count, 10);
    assert.equal(state("toy").error, "cardinality");
    assert.equal(state("density-0").cardinality.observed_count, 1);
    assert.equal(state("density-0").error, "cardinality");
    assert.equal(state("density-1").cardinality.observed_count, 2);
    assert.equal(state("density-1").error, null);
    assert.equal(state("action").error, "actions");
    assert.ok(state("wide").physics.horizontal_overflow_px > 1);
    assert.equal(state("broken").physics.broken_images, 1);
    assert.ok(state("faults").physics.failed_requests >= 1);
    assert.ok(state("faults").physics.console_errors >= 1);
    assert.equal(state("faults").physics.page_errors, 1);
  });
});
