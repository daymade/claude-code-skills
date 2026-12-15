import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { createRequire } from 'node:module';
import { resolveBrowserPath } from './browser_runtime.mjs';
import { CoverageError } from './canvas_craft_contract.mjs';

export function loadPlaywright(env = process.env) {
  const project = createRequire(path.resolve('package.json'));
  const bundled = createRequire(import.meta.url);
  const explicit = env.PLAYWRIGHT_MODULE;
  if (explicit) {
    const module = project(explicit.startsWith('.') ? path.resolve(explicit) : explicit);
    if (!module.chromium) throw new CoverageError('Explicit Playwright module has no chromium export');
    return module;
  }
  const packages = ['playwright-core', 'playwright', '@playwright/test'];
  const resolveFrom = requirers => {
    for (const requireFrom of requirers) {
      for (const name of packages) {
        try {
          const module = requireFrom(name);
          if (module.chromium) return module;
        } catch (error) {
          if (error.code !== 'MODULE_NOT_FOUND') throw error;
        }
      }
    }
    return null;
  };
  const local = resolveFrom([project, bundled]);
  if (local) return local;
  let globalRoot;
  try {
    globalRoot = execFileSync('npm', ['root', '-g'], {
      encoding: 'utf8', timeout: 3000, stdio: ['ignore', 'pipe', 'ignore'],
    }).trim();
  } catch {
    // A global npm tree is optional.
  }
  const global = globalRoot && resolveFrom([name => bundled(path.join(globalRoot, name))]);
  if (global) return global;
  throw new CoverageError('Playwright unavailable. Set PLAYWRIGHT_MODULE or provide a local/global package.');
}

export async function openBrowser(cdpUrl, env = process.env) {
  const { chromium } = loadPlaywright(env);
  if (cdpUrl) return chromium.connectOverCDP(cdpUrl, { timeout: 10000 });
  const override = env.CHROMIUM_PATH;
  const executablePath = override
    ? resolveBrowserPath({ env: { ...env, CHROME_PATH: override } })
    : undefined;
  return chromium.launch({ executablePath: executablePath || undefined, timeout: 10000 });
}

export async function act(page, action, checkpoint) {
  const locator = action.selector && page.locator(action.selector);
  switch (action.type) {
    case 'click': return locator.click();
    case 'hover': return locator.hover();
    case 'fill': return locator.fill(action.value);
    case 'select': return locator.selectOption(action.value);
    case 'press': return locator ? locator.press(action.key) : page.keyboard.press(action.key);
    case 'wheel':
      await locator.hover();
      return page.mouse.wheel(action.dx, action.dy);
    case 'drag': {
      await locator.hover();
      const box = await locator.boundingBox();
      if (!box) throw new CoverageError(`Drag handle is not visible: ${action.selector}`);
      const x = box.x + box.width / 2;
      const y = box.y + box.height / 2;
      if (!await locator.evaluate((node, point) => node.contains(document.elementFromPoint(point.x, point.y)), { x, y })) {
        throw new CoverageError(`Drag handle center cannot receive input: ${action.selector}`);
      }
      await page.mouse.move(x, y);
      await page.mouse.down();
      try {
        for (const fraction of [0.25, 0.5, 0.75, 1]) {
          await page.mouse.move(x + fraction * action.dx, y + fraction * action.dy, { steps: 2 });
          if (checkpoint) await checkpoint(fraction);
        }
      } finally {
        await page.mouse.up();
      }
      return;
    }
    default: throw new CoverageError(`Unknown action: ${action.type}`);
  }
}

// The same predicate reads both the baseline and the awaited postcondition.
export function observeState({ condition, wait }) {
  const nodes = document.querySelectorAll(condition.selector);
  const node = nodes[0];
  let value;
  switch (condition.read) {
    case 'count': value = nodes.length; break;
    case 'visible':
      value = Boolean(node?.checkVisibility({ opacityProperty: true, visibilityProperty: true })
        && node.getBoundingClientRect().width && node.getBoundingClientRect().height);
      break;
    case 'attribute': value = node ? node.getAttribute(condition.name) : undefined; break;
    case 'text': value = node?.textContent.trim(); break;
    case 'value': value = node?.value; break;
  }
  if (wait) return Object.is(value, condition.equals);
  return { value: value ?? null, matches: Object.is(value, condition.equals), count: nodes.length };
}

export function cameraProbe({ camera, command }) {
  const key = '__canvasCraftFrames';
  function measure() {
    const unique = selector => {
      const nodes = document.querySelectorAll(selector);
      return nodes.length === 1 ? nodes[0] : null;
    };
    const owner = unique(camera.selector);
    const anchors = (camera.anchors ?? []).map(unique);
    if (!owner || !owner.isConnected || anchors.some(node => !node?.getClientRects().length)) return null;
    const rect = owner.getBoundingClientRect();
    const css = getComputedStyle(owner).transform;
    const m = camera.mode === 'svg' ? owner.getScreenCTM() : new DOMMatrix(css === 'none' ? undefined : css);
    if (!m || m.is2D === false || !Math.hypot(m.a, m.b) || !Math.hypot(m.c, m.d)) return null;
    return {
      x: camera.mode === 'svg' ? m.e : rect.x, y: camera.mode === 'svg' ? m.f : rect.y,
      sx: Math.hypot(m.a, m.b), sy: Math.hypot(m.c, m.d), basis: [m.a, m.b, m.c, m.d],
      anchors: anchors.map(node => {
        const { x, y, width: w, height: h } = node.getBoundingClientRect();
        return { x, y, w, h };
      }),
    };
  }
  if (command === 'once') return measure();
  if (command === 'stop') {
    const state = globalThis[key];
    if (!state) return null;
    cancelAnimationFrame(state.raf);
    delete globalThis[key];
    return state.frames;
  }
  const state = { frames: [] };
  const tick = () => {
    state.frames.push(measure());
    if (state.frames.length < 8192) state.raf = requestAnimationFrame(tick);
  };
  globalThis[key] = state;
  tick();
}

export function waitForFrames({ count, timeoutMs }) {
  return new Promise(resolve => {
    let raf;
    const timeout = setTimeout(() => {
      cancelAnimationFrame(raf);
      resolve(false);
    }, timeoutMs);
    const tick = () => {
      if (--count > 0) raf = requestAnimationFrame(tick);
      else {
        clearTimeout(timeout);
        resolve(true);
      }
    };
    raf = requestAnimationFrame(tick);
  });
}

export function readBoxes(selectors) {
  return Object.fromEntries(selectors.map(selector => [selector,
    [...document.querySelectorAll(selector)].flatMap(node => {
      if (!node.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return [];
      const { x, y, width: w, height: h } = node.getBoundingClientRect();
      return w && h ? [{ x, y, w, h }] : [];
    }),
  ]));
}

export async function readImages(nodes) {
  const href = node => node.href.animVal || node.getAttribute('href')
    || node.getAttributeNS('http://www.w3.org/1999/xlink', 'href');
  const bounds = node => {
    const { width, height } = node.getBoundingClientRect();
    return width > 0 && height > 0
      && node.checkVisibility({ opacityProperty: true, visibilityProperty: true }) ? { width, height } : null;
  };
  const uses = [...document.querySelectorAll('svg use')].flatMap(use => {
    const reference = href(use);
    const target = reference?.startsWith('#') && document.getElementById(reference.slice(1));
    const geometry = target && bounds(use);
    return geometry ? [{ target, geometry }] : [];
  });
  return Promise.all(nodes.map(async node => {
    const html = node instanceof HTMLImageElement;
    if (!html && !(node instanceof SVGImageElement)) return { image: false };
    const direct = bounds(node);
    // Definitions can paint through live <use> instances while having no box of their own.
    const instance = !html && !direct && node.closest('defs')
      ? uses.find(use => use.target.contains(node))?.geometry : null;
    const source = html ? node.currentSrc : href(node);
    let decoder = node;
    if (!html && source) {
      decoder = new Image();
      decoder.src = source;
    }
    const decoded = Boolean(source) && await decoder.decode().then(() => true, () => false);
    return {
      image: true, kind: html ? 'html' : 'svg', decoded,
      visible: Boolean(direct || instance), renderedBy: direct ? 'element' : instance ? 'use' : null,
      ...(direct || instance || { width: 0, height: 0 }),
      naturalWidth: decoder.naturalWidth ?? 0, embedded: /^(data:image\/|blob:)/i.test(source ?? ''),
    };
  }));
}

export function readPaint(selector) {
  const nodes = [...document.querySelectorAll(selector)];
  const context = document.createElement('canvas').getContext('2d', { willReadFrequently: true });
  const channels = color => {
    const rgb = color.match(/^rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)$/u);
    if (rgb) return Number(rgb[4]) === 0 ? null : rgb.slice(1, 4).map(Number);
    if (!CSS.supports('color', color)) return null;
    context.clearRect(0, 0, 1, 1);
    context.fillStyle = color;
    context.fillRect(0, 0, 1, 1);
    const [r, g, b, a] = context.getImageData(0, 0, 1, 1).data;
    return a ? [r, g, b] : null;
  };
  const visible = node => node.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  return nodes.filter(visible).map(root => {
    const paints = [];
    const seen = new Set();
    for (const node of [root, ...root.querySelectorAll('*')].filter(visible)) {
      for (const pseudo of [null, '::before', '::after']) {
        const style = getComputedStyle(node, pseudo);
        if (pseudo && ['none', 'normal'].includes(style.content)) continue;
        const properties = ['backgroundColor'];
        if (pseudo || [...node.childNodes].some(child => child.nodeType === Node.TEXT_NODE && child.textContent.trim())
          || node instanceof HTMLInputElement || node instanceof HTMLSelectElement) {
          properties.push('color', 'webkitTextFillColor');
          if (style.textDecorationLine !== 'none') properties.push('textDecorationColor');
        }
        for (const side of ['Top', 'Right', 'Bottom', 'Left']) {
          if (parseFloat(style[`border${side}Width`]) > 0) properties.push(`border${side}Color`);
        }
        if (parseFloat(style.outlineWidth) > 0 && style.outlineStyle !== 'none') properties.push('outlineColor');
        if (node instanceof SVGElement && !['svg', 'g'].includes(node.localName)) {
          if (Number(style.fillOpacity) > 0) properties.push('fill');
          if (Number(style.strokeOpacity) > 0 && parseFloat(style.strokeWidth) > 0) properties.push('stroke');
          if (node.localName === 'stop') properties.push('stopColor');
        }
        for (const property of properties) {
          const color = style[property];
          const key = JSON.stringify([node.localName, pseudo, property, color]);
          if (seen.has(key)) continue;
          seen.add(key);
          const rgb = channels(color);
          if (rgb) paints.push({ tag: node.localName, pseudo, property, color, rgb });
        }
      }
    }
    const { x, y, width, height } = root.getBoundingClientRect();
    return { x, y, width, height, paints };
  });
}

export async function scanPng({ base64, crops }) {
  const img = new Image();
  img.src = `data:image/png;base64,${base64}`;
  await img.decode();
  const canvas = document.createElement('canvas');
  const context = canvas.getContext('2d', { willReadFrequently: true });
  return (crops ?? [{ x: 0, y: 0, width: img.width, height: img.height }]).map(crop => {
    const { x, y, width, height } = crop;
    if (x + width > img.width || y + height > img.height) return { crop, outOfBounds: true };
    canvas.width = width;
    canvas.height = height;
    context.drawImage(img, x, y, width, height, 0, 0, width, height);
    const pixels = context.getImageData(0, 0, width, height).data;
    let maxSpread = 0, tintedPixels = 0, observedPixels = 0;
    for (let offset = 0; offset < pixels.length; offset += 4) {
      if (!pixels[offset + 3]) continue;
      const [r, g, b] = [pixels[offset], pixels[offset + 1], pixels[offset + 2]];
      const spread = Math.max(r, g, b) - Math.min(r, g, b);
      maxSpread = Math.max(maxSpread, spread);
      tintedPixels += Number(spread > 0);
      observedPixels++;
    }
    return { crop, maxSpread, tintedPixels, observedPixels };
  });
}

export function titleGeometry(selectors) {
  const visible = node => node.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  const bounds = (rect, baseline, text) => ({
    x: rect.x, y: rect.y, w: rect.width, h: rect.height, baseline, text,
  });
  return selectors.flatMap(selector => [...document.querySelectorAll(selector)].filter(visible).map(node => {
    const glyphs = [];
    const sizes = new Set();
    if (node instanceof SVGTextContentElement) {
      const ctm = node.getScreenCTM();
      const characters = [...node.textContent.replace(/\s+/gu, ' ').trim()];
      for (let index = 0; ctm && index < node.getNumberOfChars(); index++) {
        const text = characters[index] || '';
        if (!text.trim()) continue;
        const { x, y, width, height } = node.getExtentOfChar(index);
        const top = new DOMPoint(x, y).matrixTransform(ctm);
        const end = new DOMPoint(x + width, y + height).matrixTransform(ctm);
        const baseline = node.getStartPositionOfChar(index).matrixTransform(ctm).y;
        glyphs.push(bounds({ x: top.x, y: top.y, width: end.x - top.x, height: end.y - top.y }, baseline, text));
      }
      sizes.add(getComputedStyle(node).fontSize);
      for (const span of node.querySelectorAll('tspan')) {
        if (visible(span) && span.textContent.trim()) sizes.add(getComputedStyle(span).fontSize);
      }
    } else {
      const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
      const range = document.createRange();
      for (let item = walker.nextNode(); item; item = walker.nextNode()) {
        if (!visible(item.parentElement)) continue;
        let offset = 0;
        for (const text of item.data) {
          range.setStart(item, offset);
          offset += text.length;
          range.setEnd(item, offset);
          if (!text.trim()) continue;
          for (const rect of range.getClientRects()) {
            if (!(rect.width > 0 && rect.height > 0)) continue;
            sizes.add(getComputedStyle(item.parentElement).fontSize);
            glyphs.push(bounds(rect, rect.bottom, text));
          }
        }
      }
    }
    return { selector, glyphs, sizes: [...sizes] };
  }));
}

export function visibleZeroes({ scope, pattern }) {
  const root = document.querySelector(scope);
  if (!root?.checkVisibility({ opacityProperty: true, visibilityProperty: true })) return null;
  const regex = new RegExp(pattern, 'u');
  const values = new Set();
  for (const node of [root, ...root.querySelectorAll('*')]) {
    if (!node.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
    const text = (node instanceof HTMLElement ? node.innerText : node.textContent)?.trim();
    const ownText = [...node.childNodes].filter(child => child.nodeType === Node.TEXT_NODE)
      .map(child => child.textContent).join('').trim();
    for (const value of new Set([text, ownText])) {
      if (value && regex.test(value)) values.add(value);
    }
  }
  return [...values];
}
