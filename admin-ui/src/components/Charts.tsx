import type { ReactNode } from "react";

/* 总览可视化组件：环形分布图（Donut）、柱状趋势图（Columns）、进度计量条（Meter）。
   纯 SVG / CSS，随主题变量自适应，不引入图表库。 */

// Theme-aware ALKAID dashboard palette: CSS variables switch between light Tailwind 500 series
// (blue / emerald / amber / red / violet / cyan / orange / slate) and the dark Abyss set.
export const PALETTE = [
  "var(--ak-chart-blue)",
  "var(--ak-chart-green)",
  "var(--ak-chart-amber)",
  "var(--ak-chart-red)",
  "var(--ak-chart-violet)",
  "var(--ak-chart-cyan)",
  "var(--ak-chart-orange)",
  "var(--ak-chart-slate)",
];

export interface Slice {
  label: string;
  value: number;
  color?: string;
  /** hover 提示里展示的原始值（如英文枚举）；缺省用 label */
  title?: string;
}

export function ChartDonut({
  items,
  size = 148,
  thickness = 15,
  centerValue,
  centerLabel,
}: {
  items: Slice[];
  size?: number;
  thickness?: number;
  centerValue?: ReactNode;
  centerLabel?: ReactNode;
}) {
  const total = items.reduce((s, x) => s + Math.max(0, x.value), 0);
  const r = (size - thickness) / 2;
  const c = 2 * Math.PI * r;
  let acc = 0;
  const arcs = items
    .filter((x) => x.value > 0)
    .map((x, i) => {
      const frac = x.value / total;
      const dash = Math.max(0, frac * c - 1.5);
      const offset = -acc * c;
      acc += frac;
      return (
        <circle
          key={x.label}
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke={x.color || PALETTE[i % PALETTE.length]}
          strokeWidth={thickness}
          strokeDasharray={`${dash} ${c - dash}`}
          strokeDashoffset={offset}
          strokeLinecap="butt"
          transform={`rotate(-90 ${size / 2} ${size / 2})`}
        />
      );
    });
  return (
    <div style={{ position: "relative", width: size, height: size, flexShrink: 0 }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label="分布图">
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke="var(--ak-meter-track)"
          strokeWidth={thickness}
        />
        {total > 0 ? arcs : null}
      </svg>
      <div
        style={{
          position: "absolute",
          inset: 0,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          pointerEvents: "none",
          gap: 1,
        }}
      >
        <div style={{ fontSize: 24, fontWeight: 600, lineHeight: 1.1, fontVariantNumeric: "tabular-nums" }}>
          {centerValue ?? total}
        </div>
        {centerLabel ? (
          <div style={{ fontSize: 11, color: "var(--ak-muted-fg)" }}>{centerLabel}</div>
        ) : null}
      </div>
    </div>
  );
}

export function ChartLegend({ items, total }: { items: Slice[]; total?: number }) {
  const sum = total ?? items.reduce((s, x) => s + Math.max(0, x.value), 0);
  return (
    <div className="ak-chart-legend">
      {items.length === 0 ? <span className="ak-chart-note">暂无数据</span> : null}
      {items.map((x, i) => {
        const pct = sum > 0 ? (x.value / sum) * 100 : 0;
        return (
          <div className="ak-chart-legend-row" key={x.label}>
            <span className="ak-chart-swatch" style={{ background: x.color || PALETTE[i % PALETTE.length] }} />
            <span className="name" title={x.title || x.label}>
              {x.label}
            </span>
            <span className="val">{x.value}</span>
            <span className="pct">{pct >= 10 || pct === 0 ? `${pct.toFixed(0)}%` : `${pct.toFixed(1)}%`}</span>
          </div>
        );
      })}
    </div>
  );
}

export function ChartColumns({
  data,
  height = 132,
  color = "var(--ak-link)",
  formatTip,
}: {
  data: { label: string; value: number; color?: string }[];
  height?: number;
  color?: string;
  formatTip?: (d: { label: string; value: number }) => string;
}) {
  const max = Math.max(1, ...data.map((d) => d.value));
  const total = data.reduce((s, d) => s + d.value, 0);
  const peak = data.find((d) => d.value === max);
  const avg = data.length ? total / data.length : 0;
  const tickEvery = Math.max(1, Math.ceil(data.length / 7));
  return (
    <div className="ak-colchart" style={{ height }}>
      <div className="ak-colchart-plot">
        {data.map((d, i) => (
          <div
            className="ak-col"
            key={i}
            title={formatTip ? formatTip(d) : `${d.label}：${d.value}`}
          >
            <div
              className="ak-col-bar"
              style={{
                height: d.value > 0 ? `${Math.max(3, (d.value / max) * 100)}%` : "0%",
                background: d.color || color,
              }}
            />
          </div>
        ))}
      </div>
      <div className="ak-colchart-axis">
        {data.map((d, i) => (
          <span key={i}>{i % tickEvery === 0 ? d.label : ""}</span>
        ))}
      </div>
      <div className="ak-chart-note" style={{ marginTop: 4 }}>
        {total > 0 ? `合计 ${total} 次 · 日均 ${avg.toFixed(1)} · 峰值 ${max}${peak ? `（${peak.label}）` : ""}` : "该时间窗内暂无记录"}
      </div>
    </div>
  );
}

export function ChartMeter({
  label,
  value,
  max,
  text,
  tone,
}: {
  label: ReactNode;
  value: number;
  max: number;
  text?: ReactNode;
  tone?: "ok" | "warn" | "bad" | "link";
}) {
  const pct = max > 0 ? Math.min(100, Math.round((value / max) * 100)) : 0;
  return (
    <div className="ak-meter">
      <div className="ak-meter-top">
        <span>{label}</span>
        <b>{text ?? `${value} / ${max}`}</b>
      </div>
      <div className="ak-meter-track">
        <div className={`ak-meter-fill ${tone || ""}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}
