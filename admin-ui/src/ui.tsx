import type { ButtonHTMLAttributes, CSSProperties, ReactNode } from "react";
import { useMemo, useState } from "react";
import { InboxOutlined } from "./icons";

/* ALKAID 风格的基础组件（PageHeader / Card / Stat / Pill / KV / DataTable / Btn） */

export function PageHeader({
  title,
  description,
  actions,
  live,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  live?: boolean;
}) {
  return (
    <div className="ak-pageheader">
      <div style={{ minWidth: 0 }}>
        <h1>
          {title}
          {live ? (
            <span style={{ display: "inline-flex", alignItems: "center", gap: 6, marginLeft: 10, fontSize: 12, fontWeight: 400, color: "var(--ak-muted-fg)", verticalAlign: "middle" }}>
              <span className="ak-dot ak-dot--live" />
              实时刷新
            </span>
          ) : null}
        </h1>
        {description ? <p>{description}</p> : null}
      </div>
      {actions ? <div className="ak-pageheader-actions">{actions}</div> : null}
    </div>
  );
}

export function Card({
  title,
  icon,
  desc,
  extra,
    children,
    pad,
    style,
    tone,
}: {
  title?: ReactNode;
  /** 标题前的小图标（22px 圆角底纹），用于快速区分卡片语义 */
  icon?: ReactNode;
  desc?: ReactNode;
  extra?: ReactNode;
    children?: ReactNode;
    pad?: boolean;
    style?: CSSProperties;
    /** Light-theme semantic accent for the title glyph tile. Dark stays monochrome. */
    tone?: "blue" | "violet" | "green" | "amber" | "cyan" | "rose";
  }) {
    return (
      <section className={pad ? "ak-card ak-card--pad" : "ak-card"} style={style} data-tone={tone || "blue"}>
      {title || extra ? (
        <div className="ak-card-head">
          <div style={{ minWidth: 0 }}>
            {title ? (
              <h2 className="ak-card-title">
                {icon ? <span className="ak-card-ico">{icon}</span> : null}
                <span>{title}</span>
              </h2>
            ) : null}
            {desc ? <p className="ak-card-desc">{desc}</p> : null}
          </div>
          {extra ? <div className="ak-row" style={{ flexShrink: 0 }}>{extra}</div> : null}
        </div>
      ) : null}
      {children}
    </section>
  );
}

export function Stat({ label, value, sub }: { label: ReactNode; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="ak-stat">
      <div className="ak-stat-label">{label}</div>
      <div className="ak-stat-value">{value}</div>
      {sub ? <div className="ak-stat-sub">{sub}</div> : null}
    </div>
  );
}

type Tone = "ok" | "warn" | "bad" | "blue" | "plain";

export function Pill({ tone = "plain", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span className={tone === "plain" ? "ak-pill" : `ak-pill ak-pill--${tone}`} title={title}>
      {children}
    </span>
  );
}

export function KV({ rows }: { rows: [ReactNode, ReactNode][] }) {
  return (
    <dl className="ak-kv">
      {rows.map(([k, v], i) => (
        <div key={i} style={{ display: "contents" }}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Empty({ children, icon }: { children?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="ak-empty">
      {icon !== null ? <span className="ak-empty-ico">{icon ?? <InboxOutlined />}</span> : null}
      <div>{children ?? "暂无数据"}</div>
    </div>
  );
}

export interface Col<T> {
  key?: string;
  title: ReactNode;
  width?: number | string;
  align?: "left" | "right";
  render?: (row: T) => ReactNode;
  className?: string;
}

export function DataTable<T>({
  columns,
  rows,
  rowKey,
  pageSize,
  empty,
  loading,
  onRowClick,
}: {
  columns: Col<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  pageSize?: number;
  empty?: ReactNode;
  /** 首次加载：表体显示加载态而不是「暂无数据」空态 */
  loading?: boolean;
  onRowClick?: (row: T) => void;
}) {
  const [page, setPage] = useState(0);
  const [ps, setPs] = useState(pageSize || 0);
  const eff = ps || pageSize || 0;
  const pages = eff ? Math.max(1, Math.ceil(rows.length / eff)) : 1;
  const cur = Math.min(page, pages - 1);
  const view = useMemo(
    () => (eff ? rows.slice(cur * eff, cur * eff + eff) : rows),
    [rows, eff, cur],
  );
  // 页码窗口：首页、末页、当前页 ±1，其余用省略号
  const pageNums = useMemo<(number | "…")[]>(() => {
    if (pages <= 7) return Array.from({ length: pages }, (_, i) => i);
    const set = new Set<number>([0, pages - 1, cur - 1, cur, cur + 1].filter((n) => n >= 0 && n < pages));
    const arr = Array.from(set).sort((a, b) => a - b);
    const out: (number | "…")[] = [];
    let prev = -1;
    for (const n of arr) {
      if (prev >= 0 && n - prev > 1) out.push("…");
      out.push(n);
      prev = n;
    }
    return out;
  }, [pages, cur]);
  const sizeOpts = Array.from(new Set([10, 20, 50, 100, pageSize || 0].filter((n) => n > 0))).sort((a, b) => a - b);
  return (
    <>
      <div className="ak-table-wrap">
        <table className="ak-table">
          <thead>
            <tr>
              {columns.map((c, i) => (
                <th key={c.key || String(i)} style={{ width: c.width, textAlign: c.align || "left" }}>
                  {c.title}
                </th>
              ))}
            </tr>
          </thead>
          <tbody aria-busy={loading || undefined}>
            {loading ? (
              // 骨架屏：4 行渐变条，比纯文字「加载中…」更接近最终布局，避免表格高度跳动。
              Array.from({ length: 4 }).map((_, i) => (
                <tr key={`ak-skel-${i}`} className="ak-skel-row">
                  {columns.map((c, j) => (
                    <td key={c.key || String(j)} style={{ textAlign: c.align || "left" }}>
                      <span className="ak-skel" style={{ width: `${38 + ((i * 17 + j * 23) % 46)}%` }} />
                    </td>
                  ))}
                </tr>
              ))
            ) : view.length === 0 ? (
              <tr>
                <td colSpan={columns.length}>
                  <Empty>{empty}</Empty>
                </td>
              </tr>
            ) : (
              view.map((r) => (
                <tr
                  key={rowKey(r)}
                  className={onRowClick ? "clickable" : undefined}
                  onClick={onRowClick ? () => onRowClick(r) : undefined}
                >
                  {columns.map((c, i) => (
                    <td key={c.key || String(i)} className={c.className} style={{ textAlign: c.align || "left" }}>
                      {c.render ? c.render(r) : String((r as unknown as Record<string, unknown>)[c.key || ""] ?? "")}
                    </td>
                  ))}
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {pageSize && rows.length > 0 ? (
        <div className="ak-table-foot">
          <span>
            共 {rows.length} 条{eff && rows.length > eff ? ` · 第 ${cur + 1} / ${pages} 页` : ""}
          </span>
          <span className="ak-row" style={{ gap: 6 }}>
            <select
              className="ak-select ak-pagesize"
              aria-label="每页条数"
              value={eff}
              onChange={(e) => {
                setPs(Number(e.target.value));
                setPage(0);
              }}
            >
              {sizeOpts.map((n) => (
                <option key={n} value={n}>
                  每页 {n} 条
                </option>
              ))}
            </select>
            {pages > 1 ? (
              <>
                <Btn size="xs" variant="outline" disabled={cur === 0} onClick={() => setPage(cur - 1)} aria-label="上一页">
                  上一页
                </Btn>
                {pageNums.map((n, i) =>
                  n === "…" ? (
                    <span key={`e${i}`} className="ak-muted">…</span>
                  ) : (
                    <button
                      key={n}
                      type="button"
                      className={n === cur ? "ak-pgbtn on" : "ak-pgbtn"}
                      aria-current={n === cur ? "page" : undefined}
                      aria-label={`第 ${n + 1} 页`}
                      onClick={() => setPage(n)}
                    >
                      {n + 1}
                    </button>
                  ),
                )}
                <Btn size="xs" variant="outline" disabled={cur >= pages - 1} onClick={() => setPage(cur + 1)} aria-label="下一页">
                  下一页
                </Btn>
              </>
            ) : null}
          </span>
        </div>
      ) : null}
    </>
  );
}

export function Btn({
  variant = "outline",
  size,
  block,
  children,
  className: extra,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "outline" | "ghost" | "danger";
  size?: "sm" | "xs";
  block?: boolean;
  className?: string;
}) {
  const cls = [
    "ak-btn",
    variant !== "outline" ? `ak-btn--${variant}` : "ak-btn--outline",
    size ? `ak-btn--${size}` : "",
    extra || "",
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <button type="button" className={cls} style={block ? { width: "100%" } : undefined} {...rest}>
      {children}
    </button>
  );
}
