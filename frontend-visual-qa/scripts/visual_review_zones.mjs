// Execute inside the browser after the final journey action.
export function inspectViewport({ cardinality, extra_zones }) {
  const width = innerWidth;
  const height = innerHeight;
  const nodes = (selector) => [...document.querySelectorAll(selector)];
  const visible = (element) => {
    const rect = element.getBoundingClientRect();
    return element.checkVisibility({ opacityProperty: true, visibilityProperty: true })
      && rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.top < height
      && rect.right > 0 && rect.left < width;
  };
  const candidates = (selector) => nodes(selector).filter(visible)
    .map((element) => ({ element, rect: element.getBoundingClientRect() }));
  const zones = [];
  const seen = new Set();
  function add(zone, rect, pad = 0) {
    const x = Math.max(0, Math.floor(rect.left - pad));
    const y = Math.max(0, Math.floor(rect.top - pad));
    const w = Math.min(width, Math.ceil(rect.right + pad)) - x;
    const h = Math.min(height, Math.ceil(rect.bottom + pad)) - y;
    const key = [x, y, w, h].join(",");
    if (w <= 0 || h <= 0 || seen.has(key)) return;
    seen.add(key);
    zones.push({ zone, css_rect: { x, y, width: w, height: h } });
  }

  const horizontal = (rect) => rect.width >= width / 2 && rect.height <= 180;
  const topbar = candidates('header,[role="banner"]').find(({ rect }) =>
    rect.top < 100 && horizontal(rect))
    ?? candidates("body > *, body > * > *").find(({ rect }) =>
      rect.top <= 12 && horizontal(rect));
  if (topbar) add("topbar", { ...topbar.rect.toJSON(), left: 0, right: width }, 6);
  const top = topbar?.rect.bottom ?? 0;
  const subbar = candidates('[role="toolbar"],.subbar,nav').find(({ element, rect }) =>
    element !== topbar?.element && !topbar?.element.contains(element)
    && rect.top >= top - 1 && rect.top < 220 && rect.height <= 120 && rect.width > rect.height);
  if (subbar) add("subbar", subbar.rect, 6);

  for (const { rect } of candidates("aside,nav")) {
    if (rect.height >= height / 2 && rect.width < width / 2
        && (rect.left < 32 || rect.right > width - 32)) add("sidebar", rect, 6);
  }
  for (const { rect } of candidates(
    'dialog[open],[role="dialog"],[role="menu"],[role="listbox"],[role="tooltip"],[aria-modal="true"],[data-state="open"]',
  )) add("active_overlay", rect, 16);

  const main = candidates('main,[role="main"]')[0]?.rect;
  const bandTop = Math.max(0, main?.top ?? subbar?.rect.bottom ?? top);
  add("primary_band", {
    left: main?.left ?? 0, right: main?.right ?? width, top: bandTop,
    bottom: Math.min(main?.bottom ?? height, bandTop + 360),
  });

  const footer = candidates('footer,[role="contentinfo"]')[0] ??
    candidates("body *").find(({ element, rect }) => horizontal(rect)
      && Math.abs(rect.bottom - height) <= 2
      && ["fixed", "sticky"].includes(getComputedStyle(element).position));
  if (footer) add("footer", footer.rect, 6);

  for (const { name, selector, pad = 0 } of extra_zones) {
    const matches = candidates(selector);
    if (!matches.length) throw new Error("Extra zone has no visible match");
    for (const { rect } of matches) add(name, rect, pad);
  }

  const observed = cardinality ? nodes(cardinality.selector).filter((element) => {
    const rect = element.getBoundingClientRect();
    const style = getComputedStyle(element);
    return rect.width > 0 && rect.height > 0 && style.display !== "none"
      && style.visibility !== "hidden" && Number.parseFloat(style.opacity) > 0
      && element.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  }).length : null;
  return {
    cardinality: cardinality ? {
      label: cardinality.label, selector: cardinality.selector, observed_count: observed, min_count: cardinality.min_count,
      passed: observed >= cardinality.min_count,
    } : null,
    physics: {
      horizontal_overflow_px: Math.max(0, document.documentElement.scrollWidth - width),
      broken_images: [...document.images].filter((img) =>
        (img.currentSrc || img.getAttribute("src")) && img.complete && !img.naturalWidth).length,
      clipped_controls: candidates('button,input,select,textarea,a[href],[role="button"]')
        .filter(({ rect }) => rect.left < -1 || rect.right > width + 1).length,
    },
    zones,
  };
}
