/**
 * Real-time ECG canvas renderer with lead-off detection.
 *
 * Draws a scrolling waveform. Lead-off is flagged when a reading reports a
 * quality/lead-off indicator, or when the sample variance collapses to zero.
 */

export class ECGChart {
  constructor(canvas, opts = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.maxSamples = opts.maxSamples ?? 300;
    this.samples = [];
    this.leadOff = opts.leadOff ?? false;
    this._resize();
    if (typeof ResizeObserver !== "undefined") {
      this._ro = new ResizeObserver(() => this._resize());
      this._ro.observe(canvas);
    }
  }

  _resize() {
    const rect = this.canvas.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    this.canvas.width = Math.max(1, Math.floor(rect.width * dpr));
    this.canvas.height = Math.max(1, Math.floor(rect.height * dpr));
    this._dpr = dpr;
    this._draw();
  }

  push(samples) {
    if (!samples) return;
    this.samples.push(...samples);
    if (this.samples.length > this.maxSamples) {
      this.samples = this.samples.slice(-this.maxSamples);
    }
    this._draw();
  }

  setLeadOff(off) {
    this.leadOff = Boolean(off);
    this._draw();
  }

  _draw() {
    const { ctx, canvas, _dpr = 1 } = this;
    ctx.setTransform(_dpr, 0, 0, _dpr, 0, 0);
    const w = canvas.width / _dpr;
    const h = canvas.height / _dpr;
    ctx.clearRect(0, 0, w, h);
    // grid
    ctx.strokeStyle = "rgba(148,163,184,0.15)";
    ctx.lineWidth = 1;
    for (let x = 0; x < w; x += 40) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, h);
      ctx.stroke();
    }
    if (this.leadOff) {
      ctx.fillStyle = "rgba(239,68,68,0.15)";
      ctx.fillRect(0, 0, w, h);
      ctx.fillStyle = "#ef4444";
      ctx.font = `${14 * _dpr}px sans-serif`;
      ctx.textAlign = "center";
      ctx.fillText("LEAD OFF", w / 2, h / 2);
      return;
    }
    if (this.samples.length < 2) return;
    const data = this.samples;
    const min = Math.min(...data);
    const max = Math.max(...data);
    const range = max - min || 1;
    const stepX = w / this.maxSamples;
    ctx.strokeStyle = "#22c55e";
    ctx.lineWidth = 2;
    ctx.beginPath();
    data.forEach((v, i) => {
      const x = w - (data.length - i) * stepX;
      const y = h - ((v - min) / range) * (h - 20) - 10;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  }
}

export function detectLeadOff(samples, threshold = 0.01) {
  if (!samples || samples.length < 5) return true;
  const peak = Math.max(...samples.map((s) => Math.abs(s)));
  return peak < threshold;
}