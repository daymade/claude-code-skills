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

const actionClasses = ["logout", "logoff", "logoutBtn", "icon-logout", "dialog"];
const brandClasses = ["brand", "site-logo", "navLogo", "siteLogo", "wordmark"];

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
    name: "two-row filter toggles keep their intentional narrow container",
    markup: `<header class="bar"><strong>Records</strong><div role="toolbar" aria-label="Filters" class="bar filters" style="width:252px;padding:0">
      <button style="width:118px" aria-pressed="false">Open</button><button style="width:118px" aria-pressed="false">Closed</button>
      <button style="width:118px" aria-pressed="false">Assigned</button><button style="width:118px" aria-pressed="false">Unassigned</button>
      </div></header>`,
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
    name: "standalone block navigation checks direct and grouped action heights",
    markup: `<nav id="actions" style="width:300px"><select style="height:40px" aria-label="Category"><option>Category</option></select> <button>Export</button></nav>
      <nav id="grouped" style="width:300px"><div><select style="height:40px" aria-label="Category"><option>Category</option></select> <button>Export</button></div></nav>`,
    css: `nav select,nav button{vertical-align:middle}`,
    expected: [
      ["toolbar-control-height-mismatch", "error", "nav#actions"],
      ["toolbar-control-height-mismatch", "error", "nav#grouped"],
    ],
  },
  {
    name: "direct grid and inline-grid toolbar controls fit on one row",
    markup: `<div role="toolbar" id="grid-tools" class="direct-grid"><select aria-label="Category"><option>Category</option></select><button>Export</button></div>
      <div role="toolbar" id="inline-tools" class="direct-grid" style="display:inline-grid"><select aria-label="Category"><option>Category</option></select><button>Export</button></div>`,
    css: `.direct-grid{display:grid;width:300px;gap:8px}.direct-grid select{width:136px}.direct-grid button{width:112px}`,
    expected: [
      ["wrapped-toolbar-row", "error", "div#grid-tools"],
      ["wrapped-toolbar-row", "error", "div#inline-tools"],
    ],
  },
  {
    name: "sidebar grids, vertical toolbars, and filter clouds can use multiple rows",
    markup: `<aside><div role="toolbar" class="direct-grid"><select aria-label="Category"><option>Category</option></select><button>Export</button></div></aside>
      <div role="toolbar" aria-orientation="vertical" class="direct-grid"><select aria-label="Category"><option>Category</option></select><button>Export</button></div>
      <header class="bar"><div role="toolbar" aria-label="Filters" class="toggle-grid">
        <button aria-pressed="false">Open</button><button aria-pressed="false">Closed</button>
        <button aria-pressed="false">Assigned</button><button aria-pressed="false">Unassigned</button>
      </div></header>`,
    css: `.direct-grid{display:grid;width:300px;gap:8px}.direct-grid select{width:136px}.direct-grid button{width:112px}
      .toggle-grid{display:grid;width:244px;grid-template-columns:repeat(2,118px);gap:8px}`,
    expected: [],
  },
  {
    name: "block navigation and grid toolbar leave room in the enclosing header",
    markup: `<header class="bar"><strong class="fill">Records</strong><nav style="width:170px">
      <div role="toolbar" style="display:grid;grid-template-columns:1fr">
        <div id="actions" class="cluster"><select class="tall" aria-label="Category"><option>All categories</option></select><button>Export</button></div>
      </div></nav></header>`,
    expected: [
      ["wrapped-toolbar-row", "error", "div#actions"],
      ["toolbar-control-height-mismatch", "error", "div#actions"],
    ],
  },
  {
    name: "stretched grid title leaves room in the toolbar row",
    markup: `<header class="spaced-grid"><strong>Records</strong><div id="actions" class="cluster">
      <select aria-label="Category"><option>Category</option></select><button>Export</button>
      </div></header>`,
    css: `.spaced-grid{display:grid;grid-template-columns:1fr 170px;gap:8px;align-items:center}`,
    expected: [["wrapped-toolbar-row", "error", "div#actions"]],
  },
  {
    name: "grid sibling consumes the space needed by wrapped controls",
    markup: `<header style="width:300px"><div role="toolbar" class="grid">
      <strong>Records</strong><div class="cluster"><select aria-label="Category"><option>Category</option></select><button>Export</button></div>
      </div></header>`,
    css: `.grid{display:grid;grid-template-columns:80px 170px;gap:8px;align-items:center}`,
    expected: [],
  },
  {
    name: "generated before and after items use available toolbar width",
    markup: `<div role="toolbar" class="cluster generated before"><select aria-label="Category"><option>Category</option></select><button>Export</button></div>
      <div role="toolbar" class="cluster generated after"><select aria-label="Category"><option>Category</option></select><button>Export</button></div>`,
    css: `.generated{width:300px}.before::before,.after::after{content:"";flex:none;width:130px;height:32px}.after::after{order:-1}`,
    expected: [],
  },
  {
    name: "set of three mixed controls can still wrap unnecessarily",
    markup: `<header class="bar"><strong>Records</strong><div id="mixed" class="cluster">
      <div role="tablist" aria-label="View"><button role="tab">List</button><button role="tab">Grid</button></div>
      <select aria-label="Category"><option>Category</option></select><button>Export</button>
      </div></header>`,
    css: `#mixed [role=tablist]{flex:none;width:144px}#mixed [role=tab]{width:auto}`,
    expected: [["wrapped-toolbar-row", "error", "div#mixed"]],
  },
  {
    name: "explicit brand artwork with a button role stays out of action-height parity",
    markup: `<header class="bar">
      <a href="#records" role="button" class="brand"><img alt="" width="72" height="72" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"></a>
      <button>Export</button></header>`,
    css: `header a,header img{display:block}`,
    expected: [],
  },
  {
    name: "compact action classes do not contain a brand token",
    markup: actionClasses.map((className) => `<header class="bar" id="case-${className}">
      <select style="height:40px" aria-label="Category"><option>Category</option></select>
      <a href="#action" role="button" class="${className}" aria-label="Sign out"><svg width="32" height="32" aria-hidden="true"><path d="M8 16h16" stroke="currentColor"/></svg></a>
      </header>`).join(""),
    css: `header a,header svg{display:block}`,
    heightDelta: 8,
    expected: actionClasses.map((className) => ["toolbar-control-height-mismatch", "error", `header#case-${className}`]),
  },
  {
    name: "standalone, hyphenated, and camel-case brand tokens exclude compact links",
    markup: brandClasses.map((className) => `<header class="bar">
      <select style="height:40px" aria-label="Category"><option>Category</option></select>
      <a href="#records" role="button" class="${className}" aria-label="Home"><svg width="32" height="32" aria-hidden="true"><circle cx="16" cy="16" r="8"/></svg></a>
      </header>`).join(""),
    css: `header a,header svg{display:block}`,
    expected: [],
  },
  {
    name: "tall image-only button link stays out of action-height parity",
    markup: `<header class="bar">
      <a href="#records" role="button" aria-label="Home"><img alt="" width="72" height="72" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"></a>
      <button>Export</button></header>`,
    css: `header a,header img{display:block}`,
    expected: [],
  },
  {
    name: "linked brand artwork stays out of action-height parity",
    markup: `<header class="bar">
      <a href="#records" class="brand" aria-label="Record directory"><img alt="" width="72" height="72" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"></a>
      <button>Export</button></header>
      <header class="bar">
        <a href="/" aria-label="Directory"><img alt="" width="72" height="72" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"></a>
        <button>Export</button>
      </header>
      <header class="bar">
        <a href="#records" id="directory-wordmark" aria-label="Record directory"><svg width="32" height="32" aria-hidden="true"><circle cx="16" cy="16" r="8"/></svg></a>
        <a href="#records"><img alt="Directory logo" width="32" height="32" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"></a>
        <button style="height:40px">Export</button>
      </header>`,
    css: `header a,header img,header svg{display:block}`,
    expected: [],
  },
  {
    name: "SVG-only action links participate in toolbar height parity",
    markup: `<header id="button-link" class="bar"><select style="height:40px" aria-label="Category"><option>Category</option></select>
      <a href="#export" role="button" aria-label="Export"><svg width="32" height="32" aria-hidden="true"><path d="M8 16h16" stroke="currentColor"/></svg></a></header>
      <header id="native-link" class="bar"><select style="height:40px" aria-label="Category"><option>Category</option></select>
      <a href="#export" aria-label="Export"><svg width="32" height="32" aria-hidden="true"><path d="M8 16h16" stroke="currentColor"/></svg></a></header>`,
    css: `header a,header svg{display:block}`,
    heightDelta: 8,
    expected: [
      ["toolbar-control-height-mismatch", "error", "header#button-link"],
      ["toolbar-control-height-mismatch", "error", "header#native-link"],
    ],
  },
  {
    name: "explicit toolbar inside a form still compares its controls",
    markup: `<form><label>Query <input></label><div id="tools" role="toolbar" class="bar">
      <select style="height:40px" aria-label="Category"><option>Category</option></select><button>Export</button>
      </div></form>`,
    expected: [["toolbar-control-height-mismatch", "error", "div#tools"]],
  },
  {
    name: "height spread of two pixels is clear, four warns, and six errors",
    markup: `<div role="toolbar" id="below" class="bar"><input style="height:34px" aria-label="Query"><button>Search</button></div>
      <div role="toolbar" id="warning" class="bar"><input style="height:36px" aria-label="Query"><button>Search</button></div>
      <div role="toolbar" id="error" class="bar"><input style="height:38px" aria-label="Query"><button>Search</button></div>`,
    expected: [
      ["toolbar-control-height-mismatch", "warning", "div#warning"],
      ["toolbar-control-height-mismatch", "error", "div#error"],
    ],
  },
  {
    name: "identical wrapped toolbar is clear at 1023px and reported at 1024px",
    markup: `<div role="toolbar" class="bar"><strong>Records</strong><div id="actions" class="cluster">
      <select class="tall" aria-label="Category"><option>All categories</option></select><button>Export</button>
      </div></div>`,
    byViewport: {
      "1023x500": [],
      "1024x500": [
        ["wrapped-toolbar-row", "error", "div#actions"],
        ["toolbar-control-height-mismatch", "error", "div#actions"],
      ],
    },
  },
];

for (const { name, markup, css = "", expected, heightDelta, byViewport = { "1200x500": expected } } of toolbarCases) {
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
${css}
</style></head><body>${markup}<main><h1>Record directory</h1></main></body></html>`);
      const result = await runScript([
        "--file", artifact,
        ...Object.keys(byViewport).flatMap((viewport) => ["--viewport", viewport]),
        "--settle-ms", "0",
        "--out", out,
      ]);
      assert.ok([0, 1].includes(result.code), result.stdout + result.stderr);
      const report = JSON.parse(await readFile(join(out, "frontend-visual-qa-report.json"), "utf8"));
      const sizes = report.viewports.map(({ width, height }) => `${width}x${height}`);
      assert.deepEqual(sizes, Object.keys(byViewport));
      for (const { viewport, width, height } of report.viewports) {
        const findings = report.issues.filter((issue) => issue.viewport === viewport
          && ["wrapped-toolbar-row", "toolbar-control-height-mismatch"].includes(issue.type));
        assert.deepEqual(findings.map(({ type, severity, selector }) => [type, severity, selector]),
          byViewport[`${width}x${height}`], `Findings at ${width}x${height}`);
        if (heightDelta !== undefined) {
          for (const { detail } of findings) {
            assert.ok(detail.endsWith(`differ in height by ${heightDelta}px.`), detail);
          }
        }
      }
    } finally {
      await rm(root, { recursive: true, force: true });
    }
  });
}
