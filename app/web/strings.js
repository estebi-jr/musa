"use strict";
/* Cuerdas de Musa. Se dibujan solo mientras se mueven: quietas no gastan nada. */

const calm = matchMedia("(prefers-reduced-motion: reduce)");

/** Base común: ajusta el lienzo a la pantalla y corre la animación solo cuando hace falta. */
class Stage {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.frame = this.frame.bind(this);
    new ResizeObserver(() => this.resize()).observe(canvas);
  }
  resize() {
    const { clientWidth: w, clientHeight: h } = this.canvas, dpr = Math.min(devicePixelRatio || 1, 2);
    if (!w || !h) return;
    Object.assign(this, { w, h });
    this.canvas.width = Math.round(w * dpr);
    this.canvas.height = Math.round(h * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.paint(performance.now());
  }
  wake() {
    if (this.awake || calm.matches) return;
    this.awake = true;
    this.last = performance.now();
    requestAnimationFrame(this.frame);
  }
  frame(now) {
    if (!this.canvas.isConnected) return void (this.awake = false);
    const dt = Math.min((now - this.last) / 1000, 0.05);
    this.last = now;
    this.awake = this.step(dt);
    if (this.w) this.paint(now);
    if (this.awake) requestAnimationFrame(this.frame);
  }
}

/** Lira: cuerdas verticales que se pulsan al cruzarlas. */
class Lyre extends Stage {
  constructor(canvas, count = 9) {
    super(canvas);
    this.strings = Array.from({ length: count }, (_, i) => ({ amp: 0, phase: 0, at: 0.5, hz: 7 + i * 0.9, thick: 3.4 - (i * 2.3) / (count - 1) }));
  }
  x(i) { return ((i + 0.5) / this.strings.length) * this.w; }
  pluck(i, amp, at = 0.5) {
    const s = this.strings[i];
    if (Math.abs(amp) < Math.abs(s.amp) * 0.6) return;
    Object.assign(s, { amp: Math.max(-15, Math.min(15, amp)), phase: Math.PI / 2, at: Math.max(0.18, Math.min(0.82, at)) });
    this.wake();
  }
  /** El puntero pasó por aquí: pulsa las cuerdas que quedaron entre el punto anterior y este. */
  cross(clientX, clientY) {
    const box = this.canvas.getBoundingClientRect(), x = clientX - box.left, before = this.px;
    this.px = x;
    if (before == null || !this.w) return;
    this.strings.forEach((_, i) => {
      const at = this.x(i);
      if ((before < at) !== (x < at)) this.pluck(i, (x - before) * 0.5 + Math.sign(x - before) * 4, (clientY - box.top) / this.h);
    });
  }
  leave() { this.px = null; }
  strum() { this.strings.forEach((_, i) => setTimeout(() => this.pluck(i, 11, 0.45), i * 55)); }
  step(dt) {
    let moving = false;
    for (const s of this.strings) {
      if (!s.amp) continue;
      s.phase += s.hz * Math.PI * 2 * dt;
      s.amp *= Math.exp(-2.4 * dt);
      if (Math.abs(s.amp) < 0.12) s.amp = 0;
      else moving = true;
    }
    return moving;
  }
  paint() {
    const { ctx, w, h } = this;
    ctx.clearRect(0, 0, w, h);
    ctx.strokeStyle = ctx.fillStyle = getComputedStyle(this.canvas).color;
    const curve = (x, bend, y) => { ctx.moveTo(x, -4); ctx.quadraticCurveTo(x + bend * 2, y, x, h + 4); };
    this.strings.forEach((s, i) => {
      const x = this.x(i), y = s.at * h, bend = s.amp * Math.sin(s.phase);
      if (s.amp) { // El borrón que deja una cuerda al vibrar.
        ctx.globalAlpha = 0.16;
        ctx.beginPath(); curve(x, s.amp, y); ctx.quadraticCurveTo(x - s.amp * 2, y, x, -4); ctx.fill();
      }
      ctx.globalAlpha = 0.5 + Math.min(0.5, Math.abs(s.amp) / 12);
      ctx.lineWidth = s.thick;
      ctx.beginPath(); curve(x, bend, y); ctx.stroke();
    });
  }
}

/** Barra de progreso hecha de una cuerda: vibra mientras se descarga y queda quieta al terminar. */
class Wire extends Stage {
  constructor(canvas) { super(canvas); Object.assign(this, { shown: 0, goal: 0, amp: 0, rest: 0, phase: 0 }); }
  set(progress, playing) {
    if (this.goal === progress && this.playing === playing) return;
    if (progress > this.goal && this.goal && playing) this.amp = 11; // Cada canción lista le da un toque.
    Object.assign(this, { goal: progress, playing, rest: playing ? 4.5 : 0 });
    if (!this.started || calm.matches) { this.started = true; this.shown = progress; if (this.w) this.paint(); }
    this.wake();
  }
  step(dt) {
    this.phase += dt * 15;
    this.shown += (this.goal - this.shown) * (1 - Math.exp(-6 * dt));
    this.amp += (this.rest - this.amp) * (1 - Math.exp(-2.6 * dt));
    if (Math.abs(this.goal - this.shown) < 0.0005) this.shown = this.goal;
    if (!this.rest && this.amp < 0.12) this.amp = 0;
    return !!(this.rest || this.amp || this.shown !== this.goal);
  }
  paint() {
    const { ctx, w, h } = this, css = getComputedStyle(this.canvas), pad = 3, long = w - pad * 2, cut = pad + long * this.shown;
    const y = (x) => { const t = (x - pad) / long; return h / 2 + this.amp * Math.sin(Math.PI * t) * (Math.sin(Math.PI * 5 * t) * Math.cos(this.phase) + 0.45 * Math.sin(Math.PI * 8 * t) * Math.cos(this.phase * 1.7)); };
    const line = (from, to, color, thick) => {
      if (to - from < 0.5) return;
      ctx.beginPath(); ctx.moveTo(from, y(from));
      for (let x = from + 5; x < to; x += 5) ctx.lineTo(x, y(x));
      ctx.lineTo(to, y(to));
      ctx.strokeStyle = color; ctx.lineWidth = thick; ctx.stroke();
    };
    ctx.clearRect(0, 0, w, h);
    ctx.lineCap = ctx.lineJoin = "round";
    line(cut, w - pad, css.borderTopColor, 3);
    line(pad, cut, css.color, 5);
  }
}
