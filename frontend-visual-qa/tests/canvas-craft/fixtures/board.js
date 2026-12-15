const fixture = document.querySelector('#fixture');
const fail = fixture.hasAttribute('data-faults') ? new URL(location.href).searchParams.get('fail') : null;
const fault = mode => fail === mode;
const gray = fault('tinted-excluded') ? '#a7a8a7' : '#aaa';
const portrait = '<svg xmlns="http://www.w3.org/2000/svg" width="30" height="30"><rect width="30" height="30" fill="#ddd"/><circle cx="15" cy="12" r="6" fill="#444"/><path d="M5 30 Q6 17 15 18 Q24 17 25 30" fill="#444"/></svg>';
fixture.innerHTML = `
  <style>
    * { box-sizing: border-box; }
    body { margin: 0; font: 16px Arial; background: white; color: #222; }
    [hidden] { display: none !important; }
    #tools { position: absolute; top: 12px; left: 18px; z-index: 1; }
    #world { position: absolute; inset: 56px auto auto 0; width: 690px; height: 470px; transform-origin: 0 0; }
    .card { position: absolute; width: 155px; height: 95px; background: #f4f4f4; border: 1px solid #bbb; padding: 6px; touch-action: none; }
    .title { margin: 0; font: 20px/23px Arial; white-space: nowrap; }
    [data-tier="1"] .title, [data-tier="2"] .title { font-size: 16px; }
    .han { font-family: "Hiragino Sans GB", "Arial Unicode MS", sans-serif; }
    #excluded { position: absolute; left: 745px; top: 115px; width: 125px; height: 60px; padding: 5px; background: #ddd; }
    #excluded:hover { background: ${gray}; }
    #detail { position: absolute; left: 740px; top: 204px; border: 1px solid #bbb; background: #eee; padding: 8px; }
    #detail footer { background: #ccc; }
    #dock { position: absolute; left: 10px; top: 612px; padding: 5px; background: #eee; }
    #dock.overlap { left: 85px; top: 140px; }
    .eyelet { position: absolute; top: 12px; width: 8px; height: 8px; background: #444; }
    #west-eyelet { right: -9px; } #east-eyelet { left: -9px; }
    #label { position: absolute; left: 295px; top: 230px; width: 90px; height: 22px; }
    #label.overlap { left: 95px; top: 87px; }
    #leader { position: absolute; left: 280px; top: 231px; width: 12px; height: 2px; background: #555; }
    #signal { color: #1754bc; }
  </style>
  <div id="tools">
    <button id="select" aria-pressed="false">Select stream</button>
    <button id="filter" aria-pressed="false">Filter</button>
    <button id="inspect" aria-expanded="false">Inspect excluded</button>
    <button id="zoom-in">Zoom in</button><button id="zoom-out">Zoom out</button>
    <button id="fit">Fit</button><button id="undo">Undo</button><button id="export">PNG</button>
    <button id="export-menu" aria-expanded="false">More export options</button>
    <button id="export-menu-png" hidden>Download PNG</button>
    <img id="portrait" alt="Reviewer" width="30" height="30">
    <svg width="66" height="30">
      <image id="direct-svg-portrait" width="30" height="30"/>
      <defs><g id="portrait-symbol"><image id="svg-portrait-template" width="30" height="30"/></g></defs>
      <use href="#portrait-symbol" x="34"/>
    </svg>
  </div>
  <main id="world" data-tier="0">
    <section id="west" class="card" style="left:80px;top:65px">
      <h1 id="latin" class="title" style="${fault('title-wrap') ? 'width:85px;white-space:normal' : ''} ${fault('font-fallback') ? 'font-family:Courier New' : ''}">Review stream</h1>
      <span id="signal">Ready</span>
      <span id="west-eyelet" class="eyelet"></span>
    </section>
    <section id="east" class="card" style="left:400px;top:65px">
      <svg width="140" height="58">
        <text id="cjk" class="title han" x="0" y="20">${fault('title-wrap') ? '<tspan x="0">规划</tspan><tspan x="0" dy="20">图</tspan>' : '规划图'}</text>
      </svg>
      <span id="east-eyelet" class="eyelet" ${fault('eyelet-missing') ? 'hidden' : ''}></span>
    </section>
    <section id="east-two" class="card" style="left:${fault('wrapped-kanban') ? 580 : 400}px;top:${fault('wrapped-kanban') ? 65 : 255}px">
      <h2 class="title">Delivery</h2>
    </section>
    <div id="legend" style="position:absolute;left:80px;top:195px">Landmark</div>
    <div id="summary" hidden style="position:absolute;left:80px;top:210px">Working summary</div>
    <div id="metrics" hidden style="position:absolute;left:80px;top:255px">4 items</div>
    ${fault('zero-noise') ? '<div id="empty-count">0 items</div>' : ''}
    <span id="label" class="${fault('arrow-overlap') ? 'overlap' : ''}">Local handoff</span><span id="leader"></span>
  </main>
  <div id="excluded">
    Excluded
    <svg width="26" height="17"><rect x="1" y="1" width="24" height="15" fill="#999" stroke="#555"/></svg>
  </div>
  <aside id="detail" hidden><p>Excluded stream</p><footer id="footer">Closed <button id="inactive" disabled>Move</button></footer></aside>
  <div id="dock" class="${fault('dock-overlap') ? 'overlap' : ''}"><button>Annotate</button></div>
`;

const get = id => document.getElementById(id);
const world = get('world');
const east = get('east');
const prior = JSON.parse(localStorage.getItem('east-position') || 'null');
if (prior) Object.assign(east.style, prior);
get('portrait').src = fault('remote-avatar') ? 'https://example.invalid/avatar.svg'
  : 'data:image/svg+xml,' + encodeURIComponent(portrait);
const embeddedPortrait = 'data:image/svg+xml,' + encodeURIComponent(portrait);
get('direct-svg-portrait').setAttributeNS('http://www.w3.org/1999/xlink', 'xlink:href', embeddedPortrait);
get('svg-portrait-template').setAttribute('href', embeddedPortrait);
const scales = [1, 1.15, 1.3];
let tier = 0;
function zoom(next) {
  tier = Math.max(0, Math.min(2, next));
  world.style.transform = `scale(${scales[tier]})`;
  world.dataset.tier = tier;
  get('legend').hidden = tier === 2;
  get('summary').hidden = tier === 0;
  get('metrics').hidden = tier < 2;
}
get('zoom-in').onclick = () => zoom(tier + 1);
get('zoom-out').onclick = () => zoom(tier - 1);
get('fit').onclick = () => zoom(0);
get('select').onclick = event => {
  event.currentTarget.setAttribute('aria-pressed', 'true');
  if (fault('camera-drift')) {
    world.style.transform = 'translateX(8px)';
    setTimeout(() => zoom(tier), 70);
  }
};
get('filter').onclick = event => event.currentTarget.setAttribute('aria-pressed', 'true');
get('inspect').onclick = event => {
  event.currentTarget.setAttribute('aria-expanded', 'true');
  get('detail').hidden = false;
};
function downloadPng() {
  const canvas = document.createElement('canvas');
  canvas.width = 20;
  canvas.height = 20;
  const context = canvas.getContext('2d');
  context.fillStyle = gray;
  context.fillRect(0, 0, 20, 20);
  const link = document.createElement('a');
  link.href = canvas.toDataURL('image/png');
  link.download = 'board.png';
  link.click();
}
get('export').onclick = downloadPng;
get('export-menu').onclick = () => {
  get('export-menu').setAttribute('aria-expanded', 'true');
  get('export-menu-png').hidden = false;
};
get('export-menu-png').onclick = downloadPng;
let undo, start;
const position = () => ({ left: east.style.left, top: east.style.top });
const save = () => localStorage.setItem('east-position', JSON.stringify(position()));
east.onpointerdown = event => {
  undo = position();
  start = { x: event.clientX, y: event.clientY };
  east.setPointerCapture(event.pointerId);
};
east.onpointermove = event => {
  if (!start) return;
  east.style.left = parseFloat(undo.left) + (event.clientX - start.x) / scales[tier] + 'px';
  east.style.top = parseFloat(undo.top) + (event.clientY - start.y) / scales[tier] + 'px';
};
east.onpointerup = () => { start = null; save(); };
get('undo').onclick = () => {
  if (!undo) return;
  Object.assign(east.style, undo);
  save();
};
