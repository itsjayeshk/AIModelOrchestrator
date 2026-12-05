"use client";

import { useState } from "react";
import type { Experiment } from "@/lib/api";
import { pct, strategyName, usd } from "@/lib/format";

const W = 640, H = 340, M = { l: 56, r: 24, t: 16, b: 48 };
const BASELINES = new Set(["direct", "always_ensemble"]);

type Pt = { id: string; label: string; x: number; y: number; baseline: boolean };
type Spot = { key: string; x: number; y: number; pts: Pt[] };

function ticks(lo: number, hi: number, n = 4): number[] {
  return Array.from({ length: n + 1 }, (_, i) => lo + ((hi - lo) * i) / n);
}

/** Accuracy against cost per query. Identity is by direct label and marker shape, not colour. */
export function AccuracyCostChart({ experiments }: { experiments: Experiment[] }) {
  const [hover, setHover] = useState<string | null>(null);
  const pts: Pt[] = experiments.flatMap((e) => {
    const a = e.summary.accuracy?.value, c = e.summary.cost?.per_query_usd;
    return a == null || c == null ? [] : [{ id: e.id, label: strategyName(e.strategy), x: c, y: a, baseline: BASELINES.has(e.strategy) }];
  });
  if (pts.length < 2) {
    return <p className="text-sm text-ink-2">Accuracy against cost needs at least two runs with both a ground-truth accuracy and a known cost per query. Use the table below.</p>;
  }
  const xMax = Math.max(...pts.map((p) => p.x)) * 1.15 || 1;
  const xMin = -xMax * 0.05; // keep points at $0 off the axis line
  const yLo = Math.max(0, Math.floor((Math.min(...pts.map((p) => p.y)) - 0.05) * 20) / 20);
  const yHi = Math.min(1, Math.ceil((Math.max(...pts.map((p) => p.y)) + 0.05) * 20) / 20);
  const sx = (v: number) => M.l + ((v - xMin) / (xMax - xMin)) * (W - M.l - M.r);
  const sy = (v: number) => H - M.b - ((v - yLo) / (yHi - yLo || 1)) * (H - M.t - M.b);
  // Runs with identical accuracy and cost share one marker; their labels are stacked so none is hidden.
  const spots = new Map<string, Spot>();
  for (const p of pts) {
    const key = `${p.x.toPrecision(8)}|${p.y.toPrecision(8)}`;
    const spot = spots.get(key) ?? { key, x: p.x, y: p.y, pts: [] };
    spot.pts.push(p);
    spots.set(key, spot);
  }
  const h = pts.find((p) => p.id === hover);

  return (
    <figure className="relative">
      <figcaption className="mb-1 text-sm font-medium">Accuracy against cost per query</figcaption>
      <div className="mb-2 flex gap-4 text-xs text-ink-2" aria-label="Legend">
        <span className="flex items-center gap-1.5"><svg width="12" height="12"><circle cx="6" cy="6" r="4.5" fill="var(--ink)" /></svg>DEO strategy</span>
        <span className="flex items-center gap-1.5"><svg width="12" height="12"><circle cx="6" cy="6" r="4" fill="var(--bg)" stroke="var(--ink)" strokeWidth="1.8" /></svg>Baseline</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label={`Scatter plot of accuracy against cost per query for ${pts.length} runs. The same values are in the table below.`}>
        {ticks(yLo, yHi).map((t) => (
          <g key={t}>
            <line x1={M.l} x2={W - M.r} y1={sy(t)} y2={sy(t)} stroke="var(--line)" />
            <text x={M.l - 8} y={sy(t) + 4} textAnchor="end" fontSize="11" fill="var(--ink-2)">{pct(t, 0)}</text>
          </g>
        ))}
        {ticks(0, xMax).map((t) => (
          <text key={t} x={sx(t)} y={H - M.b + 18} textAnchor="middle" fontSize="11" fill="var(--ink-2)">{usd(t)}</text>
        ))}
        <line x1={M.l} x2={W - M.r} y1={H - M.b} y2={H - M.b} stroke="var(--line-strong)" />
        <text x={(M.l + W - M.r) / 2} y={H - 6} textAnchor="middle" fontSize="12" fill="var(--ink-2)">Estimated cost per query (USD)</text>
        <text transform={`translate(14 ${(M.t + H - M.b) / 2}) rotate(-90)`} textAnchor="middle" fontSize="12" fill="var(--ink-2)">Accuracy</text>
        {[...spots.values()].map((sp) => {
          const cx = sx(sp.x), cy = sy(sp.y), right = cx < W - 170;
          const allBase = sp.pts.every((p) => p.baseline);
          const lines = sp.pts.map((p) => p.label);
          const first = cy + 4 - ((lines.length - 1) * 14) / 2;
          return (
            <g key={sp.key} tabIndex={0} role="img"
              aria-label={sp.pts.map((p) => `${p.label}: accuracy ${pct(p.y)}, cost per query ${usd(p.x)}`).join("; ")}
              onMouseEnter={() => setHover(sp.pts[0].id)} onMouseLeave={() => setHover(null)}
              onFocus={() => setHover(sp.pts[0].id)} onBlur={() => setHover(null)}>
              <circle cx={cx} cy={cy} r={16} fill="transparent" />
              <circle cx={cx} cy={cy} r={allBase ? 5 : 6} fill={allBase ? "var(--bg)" : "var(--ink)"} stroke={allBase ? "var(--ink)" : "var(--bg)"} strokeWidth={2} />
              <text x={right ? cx + 11 : cx - 11} y={first} textAnchor={right ? "start" : "end"} fontSize="12" fill="var(--ink)" stroke="var(--bg)" strokeWidth="3" paintOrder="stroke">
                {lines.map((l, i) => <tspan key={l} x={right ? cx + 11 : cx - 11} dy={i === 0 ? 0 : 14}>{l}</tspan>)}
              </text>
            </g>
          );
        })}
      </svg>
      {h && (
        <div role="tooltip" className="pointer-events-none absolute right-2 top-9 rounded-control border border-line bg-bg px-3 py-2 text-xs shadow-sm">
          {pts.filter((p) => p.x === h.x && p.y === h.y).map((p) => <div key={p.id} className="font-medium">{p.label}</div>)}
          <div className="text-ink-2">Accuracy {pct(h.y)}, {usd(h.x)} per query</div>
        </div>
      )}
    </figure>
  );
}
