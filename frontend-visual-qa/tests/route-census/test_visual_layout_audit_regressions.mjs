import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import { dirname, join, resolve } from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import test from "node:test";

const TEST_DIR = dirname(fileURLToPath(import.meta.url));
const SCRIPT = resolve(TEST_DIR, "../../scripts/visual_layout_audit.mjs");

function projectHasPlaywright() {
  const require = createRequire(join(process.cwd(), "package.json"));
  for (const name of ["playwright", "@playwright/test", "playwright-core"]) {
    try {
      if (require(name)?.chromium) return true;
    } catch { /* try the next installed layout */ }
  }
  return false;
}

function runScript(args) {
  return new Promise((resolveRun) => {
    const child = spawn(process.execPath, [SCRIPT, ...args], { cwd: process.cwd() });
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (chunk) => { stdout += chunk; });
    child.stderr.on("data", (chunk) => { stderr += chunk; });
    child.on("close", (code) => resolveRun({ code, stdout, stderr }));
  });
}

test("wrapped-control ignores same-baseline icon/text and non-control semantic containers", async (t) => {
  if (!projectHasPlaywright()) {
    return t.skip("Run from the audited project that supplies Playwright; browser behavior is unverified here.");
  }
  const root = await mkdtemp(join(os.tmpdir(), "visual-layout-lines-"));
  const artifact = join(root, "fixture.html");
  const out = join(root, "evidence");
  await writeFile(artifact, `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Line grouping calibration</title><style>
body{margin:0;font:16px/1.3 Arial,sans-serif}main{padding:20px}
.control{display:inline-block;padding:8px 12px;font:16px/24px Arial,sans-serif;white-space:nowrap}
.arrow{margin-right:6px;font-size:12px;vertical-align:text-top}
.topic-nav{width:120px;margin-top:12px}.wrap{display:inline-block;width:52px;white-space:normal;margin-top:12px}
</style></head><body><main><h1>Line grouping calibration</h1>
<button id="same-baseline" class="control"><span class="arrow">→</span><span>Continue</span></button>
<div id="semantic" class="topic-nav">Related navigation context</div>
<nav id="semantic-nav" class="nav wrap">Navigation context</nav>
<div id="nav-container" class="nav wrap">Navigation container</div>
<div id="menu-item" class="menu-item wrap" tabindex="0">Menu action now</div>
<a id="wrapped-anchor" class="link wrap" href="/next">Continue now</a>
<div id="role-button" class="wrap" role="button" tabindex="0">Role action now</div>
<button id="wrapped" class="wrap">Continue now</button></main></body></html>`);
  try {
    const result = await runScript([
      "--file", artifact,
      "--viewport", "1200x400",
      "--settle-ms", "0",
      "--out", out,
    ]);
    assert.equal(result.code, 1, result.stdout + result.stderr);
    const report = JSON.parse(await readFile(join(out, "frontend-visual-qa-report.json"), "utf8"));
    const wrapped = report.issues.filter((issue) => issue.type === "wrapped-control");
    assert.deepEqual(wrapped.map((issue) => issue.selector), [
      "div#menu-item",
      "a#wrapped-anchor",
      "div#role-button",
      "button#wrapped",
    ]);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

const toolbarCases = [
  {
    name: "uniform header and subbar controls",
    markup: `<header class="bar"><strong>Records</strong><button>Help</button><button class="icon" aria-label="Close">×</button></header>
      <div class="bar subbar">
        <div role="tablist" aria-label="View"><button role="tab">List</button><button role="tab">Grid</button></div>
        <select aria-label="Category"><option>All categories</option></select><button>Export</button>
      </div>
      <form class="bar"><input aria-label="Query" style="height:40px"><button>Search</button></form>
      <article class="card"><div class="bar"><input aria-label="Name" style="height:40px"><button>Save</button></div></article>
      <div style="overflow:hidden;height:1px"><header class="bar"><input aria-label="Hidden" style="height:40px"><button>Save</button></header></div>`,
    expected: [],
  },
  {
    name: "filter chips that require multiple rows",
    markup: `<header class="bar"><strong>Records</strong><div role="toolbar" aria-label="Filters" class="bar filters">
        ${Array.from({ length: 8 }, (_, index) => `<button aria-pressed="false" ${index === 0 ? 'class="tall"' : ""}>Filter ${index + 1}</button>`).join("")}
      </div><button>Export</button></header>`,
    expected: [],
  },
  {
    name: "wrapped subbar with room to keep its controls on one row",
    markup: `<div class="bar subbar"><strong class="fill"><span>Records</span></strong><div id="actions" class="cluster">
      <select class="tall" aria-label="Category"><option>All categories</option></select><button>Export</button>
      </div></div>`,
    expected: [
      ["wrapped-toolbar-row", "error", "div#actions"],
      ["toolbar-control-height-mismatch", "error", "div#actions"],
    ],
  },
  {
    name: "single-row toolbar height mismatch",
    markup: `<div role="toolbar" id="tools" class="bar" aria-label="Actions">
      <select class="card-filter" style="height:40px" aria-label="Category"><option>All categories</option></select><button>Export</button>
      </div>`,
    expected: [["toolbar-control-height-mismatch", "error", "div#tools"]],
  },
  {
    name: "five-pixel difference warns at the desktop boundary",
    markup: `<header id="fixed" class="bar" style="position:fixed">
      <input style="height:37px" aria-label="Query"><button>Search</button></header>`,
    viewport: "1024x500",
    expected: [["toolbar-control-height-mismatch", "warning", "header#fixed"]],
  },
  {
    name: "narrow viewports permit a wrapped toolbar",
    markup: `<div role="toolbar" class="bar"><strong>Records</strong><div class="cluster">
      <select class="tall" aria-label="Category"><option>All categories</option></select><button>Export</button>
      </div></div>`,
    viewport: "1023x500",
    expected: [],
  },
];

for (const { name, markup, viewport = "1200x500", expected } of toolbarCases) {
  test(`desktop toolbar geometry: ${name}`, async (t) => {
    if (!projectHasPlaywright()) {
      return t.skip("Run from the audited project that supplies Playwright; browser behavior is unverified here.");
    }
    const root = await mkdtemp(join(os.tmpdir(), "visual-layout-toolbar-"));
    const artifact = join(root, "fixture.html");
    const out = join(root, "evidence");
    try {
      await writeFile(artifact, `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Toolbar geometry calibration</title><style>
body{margin:0;font:16px Arial,sans-serif}main{padding:16px}
.bar,.cluster,[role=tablist]{display:flex;align-items:center;gap:8px}
.bar{padding:8px 16px}button,input,select{box-sizing:border-box;height:32px}
.fill{flex:1}.cluster{width:170px;flex-wrap:wrap}
.cluster select{width:136px}.cluster button{width:112px}.tall{height:38px}
.filters{width:350px;flex-wrap:wrap}.filters button{width:132px}
.icon{width:24px;height:24px}.card,.card>.bar{margin:0}
</style></head><body>${markup}<main><h1>Record directory</h1></main></body></html>`);
      const result = await runScript([
        "--file", artifact,
        "--viewport", viewport,
        "--settle-ms", "0",
        "--out", out,
      ]);
      assert.ok([0, 1].includes(result.code), result.stdout + result.stderr);
      const report = JSON.parse(await readFile(join(out, "frontend-visual-qa-report.json"), "utf8"));
      const findings = report.issues
        .filter(({ type }) => type === "wrapped-toolbar-row" || type === "toolbar-control-height-mismatch")
        .map(({ type, severity, selector }) => [type, severity, selector]);
      assert.deepEqual(findings, expected);
    } finally {
      await rm(root, { recursive: true, force: true });
    }
  });
}
