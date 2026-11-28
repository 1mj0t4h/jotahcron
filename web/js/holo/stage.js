import { stageSize, stageTransform, toCssMatrix3d } from './homography.js';
import { TINT_CSS } from './config.js';

const STYLE_ID = 'holo-style';
const REAL_CAPTION = '#f2f2f2';
const STYLE = `
.holo-host{overflow:hidden;background:#000;}
.holo-stage{position:absolute;left:0;top:0;transform-origin:0 0;background:#000;overflow:hidden;}
.holo-stage>canvas{position:absolute;inset:0;width:100%;height:100%;display:block;}
.holo-grid{visibility:hidden;}
.holo-caption{position:absolute;left:8%;right:8%;bottom:6%;text-align:center;pointer-events:none;
  font:500 clamp(18px,3.4vmin,44px)/1.3 "Segoe UI",system-ui,sans-serif;letter-spacing:.02em;
  display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;line-clamp:2;overflow:hidden;
  opacity:0;transition:opacity .45s ease;}
.holo-caption.on{opacity:1;}
.holo-title{position:absolute;left:6%;right:6%;top:4.5%;text-align:center;pointer-events:none;
  font:600 clamp(18px,4.4vmin,54px)/1.25 "Segoe UI",system-ui,sans-serif;letter-spacing:.03em;
  white-space:nowrap;overflow:hidden;text-overflow:ellipsis;opacity:0;transition:opacity .4s ease;}
.holo-title.on{opacity:1;}
`;

function injectStyle() {
  if (document.getElementById(STYLE_ID)) return;
  const style = document.createElement('style');
  style.id = STYLE_ID;
  style.textContent = STYLE;
  document.head.appendChild(style);
}

export class Stage {
  constructor(container) {
    injectStyle();
    this.container = container;
    this.addedHostClass = !container.classList.contains('holo-host');
    container.classList.add('holo-host');
    this.positionedHost = getComputedStyle(container).position === 'static';
    if (this.positionedHost) container.style.position = 'relative';
    this.element = document.createElement('div');
    this.element.className = 'holo-stage';
    this.canvas = document.createElement('canvas');
    this.grid = document.createElement('canvas');
    this.grid.className = 'holo-grid';
    this.caption = document.createElement('div');
    this.caption.className = 'holo-caption';
    this.caption.setAttribute('aria-live', 'polite');
    this.title = document.createElement('div');
    this.title.className = 'holo-title';
    this.element.append(this.canvas, this.grid, this.caption, this.title);
    container.appendChild(this.element);
    this.width = 1;
    this.height = 1;
    this.windowWidth = 1;
    this.windowHeight = 1;
    this.captionTimer = 0;
    this.titleTimer = 0;
    this.titleClearTimer = 0;
  }

  layout(calibration) {
    this.windowWidth = Math.max(1, this.container.clientWidth);
    this.windowHeight = Math.max(1, this.container.clientHeight);
    [this.width, this.height] = stageSize(this.windowWidth, this.windowHeight, calibration);
    this.element.style.width = `${this.width}px`;
    this.element.style.height = `${this.height}px`;
    const m = stageTransform(this.windowWidth, this.windowHeight, calibration);
    if (!m) return false;
    this.element.style.transform = toCssMatrix3d(m);
    return true;
  }

  styleCaption(tint, mode, visible) {
    const color = tint === null ? REAL_CAPTION : TINT_CSS[tint] || TINT_CSS.natural;
    const s = this.caption.style;
    s.color = color;
    s.textShadow = tint === null ? 'none' : `0 0 4px ${color}, 0 0 14px ${color}, 0 0 28px ${color}`;
    s.display = visible ? '' : 'none';
    s.transform = mode === 'pepper' ? 'scaleX(-1)' : '';
    if (mode === 'fan') {
      const d = Math.min(this.width, this.height);
      s.left = s.right = `${(this.width - d * 0.7) / 2}px`;
      s.bottom = `${(this.height - d) / 2 + d * 0.13}px`;
    } else {
      s.left = s.right = s.bottom = '';
    }
    const t = this.title.style;
    t.color = s.color;
    t.textShadow = s.textShadow;
    t.transform = s.transform;
    t.display = mode === 'pyramid' ? 'none' : '';
    if (mode === 'fan') {
      const d = Math.min(this.width, this.height);
      t.left = t.right = `${(this.width - d * 0.7) / 2}px`;
      t.top = `${(this.height - d) / 2 + d * 0.06}px`;
    } else {
      t.left = t.right = t.top = '';
    }
  }

  setTitle(text, seconds = 3.5) {
    clearTimeout(this.titleTimer);
    clearTimeout(this.titleClearTimer);
    if (!text) {
      this.title.classList.remove('on');
      this.titleClearTimer = setTimeout(() => { this.title.textContent = ''; }, 450);
      return;
    }
    this.title.textContent = text;
    this.title.classList.add('on');
    const ms = Math.max(0.5, Number(seconds) || 3.5) * 1000;
    this.titleTimer = setTimeout(() => this.setTitle(null), ms);
  }

  setCaption(text) {
    clearTimeout(this.captionTimer);
    if (text) {
      this.caption.textContent = text;
      this.caption.classList.add('on');
    } else {
      this.caption.classList.remove('on');
      this.captionTimer = setTimeout(() => { this.caption.textContent = ''; }, 500);
    }
  }

  dispose() {
    clearTimeout(this.captionTimer);
    clearTimeout(this.titleTimer);
    clearTimeout(this.titleClearTimer);
    this.element.remove();
    if (this.addedHostClass) this.container.classList.remove('holo-host');
    if (this.positionedHost) this.container.style.position = '';
  }
}
