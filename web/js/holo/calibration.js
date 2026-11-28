import { DEFAULT_DISPLAY } from './config.js';

const GREEN = '#00ff3c';
const HANDLE_STYLE = `
.holo-cal{position:absolute;inset:0;pointer-events:none;z-index:10;font:600 14px/1.4 "Segoe UI",system-ui,sans-serif;color:${GREEN};}
.holo-cal[hidden]{display:none;}
.holo-cal-handle{position:absolute;width:44px;height:44px;margin:-22px 0 0 -22px;border:2px solid ${GREEN};border-radius:50%;
  box-sizing:border-box;display:flex;align-items:center;justify-content:center;pointer-events:auto;touch-action:none;
  cursor:grab;background:rgba(0,0,0,.6);user-select:none;}
.holo-cal-handle.sel{background:${GREEN};color:#000;}
.holo-cal-help{position:absolute;left:50%;top:12px;transform:translateX(-50%);background:#000;border:1px solid ${GREEN};
  padding:6px 12px;white-space:nowrap;max-width:96vw;overflow:hidden;text-overflow:ellipsis;}
`;
const HELP = 'Calibración: arrastra las esquinas · 1-4 elegir · flechas mover (Shift: más) · R restablecer · ' +
  'M espejo X · V espejo Y · T rotar · +/- escala · Enter o Esc terminar';

export class Calibration {
  constructor(stage, { getDisplay, onChange, onFinish }) {
    this.stage = stage;
    this.getDisplay = getDisplay;
    this.onChange = onChange;
    this.onFinish = onFinish;
    this.active = false;
    this.selected = 0;
    this.drag = null;

    const style = document.createElement('style');
    style.textContent = HANDLE_STYLE;
    this.layer = document.createElement('div');
    this.layer.className = 'holo-cal';
    this.layer.hidden = true;
    const help = document.createElement('div');
    help.className = 'holo-cal-help';
    help.textContent = HELP;
    this.layer.append(style, help);
    this.handles = [0, 1, 2, 3].map((i) => {
      const h = document.createElement('div');
      h.className = 'holo-cal-handle';
      h.textContent = String(i + 1);
      h.addEventListener('pointerdown', (ev) => this.#startDrag(ev, i));
      this.layer.appendChild(h);
      return h;
    });
    stage.container.appendChild(this.layer);

    this.onKey = (ev) => this.#key(ev);
    this.onMove = (ev) => this.#moveDrag(ev);
    this.onUp = (ev) => this.#endDrag(ev);
  }

  setActive(on) {
    if (on === this.active) return;
    this.active = on;
    this.layer.hidden = !on;
    this.stage.grid.style.visibility = on ? 'visible' : 'hidden';
    if (on) {
      window.addEventListener('keydown', this.onKey);
      this.refresh();
    } else {
      window.removeEventListener('keydown', this.onKey);
      this.drag = null;
    }
  }

  refresh() {
    if (!this.active) return;
    const { calibration, mode } = this.getDisplay();
    const w = this.stage.windowWidth, h = this.stage.windowHeight;
    calibration.corners.forEach(([x, y], i) => {
      const el = this.handles[i];
      el.style.left = `${x * w}px`;
      el.style.top = `${y * h}px`;
      el.classList.toggle('sel', i === this.selected);
    });
    this.#drawGrid(mode);
  }

  #drawGrid(mode) {
    const canvas = this.stage.grid;
    const dpr = window.devicePixelRatio || 1;
    const w = this.stage.width, h = this.stage.height;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    const g = canvas.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.fillStyle = '#000';
    g.fillRect(0, 0, w, h);
    g.strokeStyle = GREEN;
    g.fillStyle = GREEN;
    g.lineWidth = 1;
    g.beginPath();
    for (let i = 1; i < 8; i++) {
      g.moveTo((w * i) / 8 + 0.5, 0);
      g.lineTo((w * i) / 8 + 0.5, h);
      g.moveTo(0, (h * i) / 8 + 0.5);
      g.lineTo(w, (h * i) / 8 + 0.5);
    }
    g.stroke();
    g.lineWidth = 4;
    g.strokeRect(2, 2, w - 4, h - 4);
    const cx = w / 2, cy = h / 2, arm = Math.min(w, h) * 0.08;
    g.lineWidth = 3;
    g.beginPath();
    g.moveTo(cx - arm, cy); g.lineTo(cx + arm, cy);
    g.moveTo(cx, cy - arm); g.lineTo(cx, cy + arm);
    g.stroke();
    const side = Math.min(w, h);
    g.lineWidth = 2;
    g.beginPath();
    if (mode === 'fan') {
      g.arc(cx, cy, side / 2 - 2, 0, Math.PI * 2);
    } else if (mode === 'pyramid') {
      g.rect(cx - side / 2 + 2, cy - side / 2 + 2, side - 4, side - 4);
      g.moveTo(cx - side / 2, cy - side / 2); g.lineTo(cx + side / 2, cy + side / 2);
      g.moveTo(cx + side / 2, cy - side / 2); g.lineTo(cx - side / 2, cy + side / 2);
    } else {
      g.arc(cx, cy, side * 0.25, 0, Math.PI * 2);
    }
    g.stroke();
    g.font = `700 ${Math.round(side * 0.05)}px "Segoe UI",system-ui,sans-serif`;
    g.textBaseline = 'middle';
    g.textAlign = 'center';
    const pad = side * 0.06;
    [[pad, pad], [w - pad, pad], [w - pad, h - pad], [pad, h - pad]].forEach(([x, y], i) => g.fillText(String(i + 1), x, y));
  }

  #corners() {
    return this.getDisplay().calibration.corners.map((p) => [...p]);
  }

  #setCorner(i, x, y) {
    const corners = this.#corners();
    corners[i] = [x, y];
    this.onChange({ corners });
  }

  #startDrag(ev, i) {
    ev.preventDefault();
    this.selected = i;
    this.drag = { id: ev.pointerId, handle: ev.currentTarget, index: i };
    ev.currentTarget.setPointerCapture(ev.pointerId);
    ev.currentTarget.addEventListener('pointermove', this.onMove);
    ev.currentTarget.addEventListener('pointerup', this.onUp);
    ev.currentTarget.addEventListener('pointercancel', this.onUp);
    this.refresh();
  }

  #moveDrag(ev) {
    if (!this.drag || ev.pointerId !== this.drag.id) return;
    const rect = this.stage.container.getBoundingClientRect();
    this.#setCorner(this.drag.index, (ev.clientX - rect.left) / rect.width, (ev.clientY - rect.top) / rect.height);
  }

  #endDrag(ev) {
    if (!this.drag || ev.pointerId !== this.drag.id) return;
    const h = this.drag.handle;
    h.removeEventListener('pointermove', this.onMove);
    h.removeEventListener('pointerup', this.onUp);
    h.removeEventListener('pointercancel', this.onUp);
    this.drag = null;
  }

  #key(ev) {
    const cal = this.getDisplay().calibration;
    const step = ev.shiftKey ? 0.01 : 0.001;
    const arrows = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    const key = ev.key.length === 1 ? ev.key.toLowerCase() : ev.key;
    if (key >= '1' && key <= '4') {
      this.selected = Number(key) - 1;
      this.refresh();
    } else if (key in arrows) {
      const [dx, dy] = arrows[key];
      const [x, y] = cal.corners[this.selected];
      this.#setCorner(this.selected, x + dx * step, y + dy * step);
    } else if (key === 'r') {
      this.onChange(JSON.parse(JSON.stringify(DEFAULT_DISPLAY.calibration)));
    } else if (key === 'm') {
      this.onChange({ mirror_x: !cal.mirror_x });
    } else if (key === 'v') {
      this.onChange({ mirror_y: !cal.mirror_y });
    } else if (key === 't') {
      this.onChange({ rotate: (cal.rotate + 90) % 360 });
    } else if (key === '+' || key === '=') {
      this.onChange({ scale: cal.scale + 0.02 });
    } else if (key === '-' || key === '_') {
      this.onChange({ scale: cal.scale - 0.02 });
    } else if (key === 'Enter' || key === 'Escape') {
      this.onFinish();
    } else {
      return;
    }
    ev.preventDefault();
  }

  dispose() {
    this.setActive(false);
    this.layer.remove();
  }
}
