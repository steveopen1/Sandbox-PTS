import { useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import {
  AppstoreOutlined,
  ArrowRightOutlined,
  BarChartOutlined,
  DeploymentUnitOutlined,
  HistoryOutlined,
  MessageOutlined,
  PieChartOutlined,
  RightOutlined,
  SafetyCertificateOutlined,
  ThunderboltOutlined,
  ToolOutlined,
  TrophyOutlined,
  ContainerIcon,
} from "../icons";
import { api, basePath } from "../api";
import type { Overview, RunSummary } from "../types";
import { Btn, Card, Empty, KV, PageHeader, Pill } from "../ui";
import { ChartColumns, ChartDonut, ChartLegend, ChartMeter, PALETTE, type Slice } from "../components/Charts";
import {
  OUTCOME_COLORS,
  STATUS_COLORS,
  fmtTime,
  outcomeLabel,
  outcomeTone,
  statusLabel,
  statusTone,
} from "../labels";

function fmtUptime(ok: boolean | null | undefined) {
  return ok === null || ok === undefined ? "未知" : ok ? "正常" : "异常";
}

function dayKey(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function Kpi({
  icon,
  tone,
  accent = "blue",
  label,
  value,
  sub,
  onClick,
}: {
  icon: ReactNode;
  tone?: "ok" | "warn" | "bad";
  accent?: "blue" | "violet" | "green" | "amber" | "cyan" | "rose";
  label: ReactNode;
  value: ReactNode;
  sub?: ReactNode;
  /** 传入后整卡可点击（进入对应页面），并显示右上角箭头提示 */
  onClick?: () => void;
}) {
  const body = (
    <>
      <div className="ak-kpi-top">
        <span className={tone ? `ak-kpi-ico ${tone}` : "ak-kpi-ico"}>{icon}</span>
        <span className="ak-kpi-label">{label}</span>
      </div>
      <div className="ak-kpi-value">{value}</div>
      {sub ? <div className="ak-kpi-sub">{sub}</div> : null}
    </>
  );
  if (!onClick) return <div className="ak-kpi" data-accent={accent}>{body}</div>;
  return (
    <button type="button" className="ak-kpi" data-accent={accent} onClick={onClick} title={`前往「${typeof label === "string" ? label : "详情"}」`}>
      {body}
      <RightOutlined className="ak-kpi-go" aria-hidden="true" />
    </button>
  );
}

export default function OverviewPage({ tick, go }: { tick: number; go?: (key: string) => void }) {
  const [data, setData] = useState<Overview | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [runsErr, setRunsErr] = useState("");
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    api<Overview>("/api/admin/overview")
      .then((d) => {
        if (alive) {
          setData(d);
          setErr("");
        }
      })
      .catch((e) => {
        if (alive) setErr(String(e?.message || e));
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    api<RunSummary[]>("/api/admin/runs?limit=300")
      .then((d) => {
        if (alive) {
          setRuns(d || []);
          setRunsErr("");
        }
      })
      .catch((e) => {
        if (!alive) return;
        setRunsErr(String(e?.message || e));
      });
    return () => {
      alive = false;
    };
  }, [tick]);

  const trend = useMemo(() => {
    const days: { label: string; key: string; value: number }[] = [];
    const now = new Date();
    for (let i = 13; i >= 0; i -= 1) {
      const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() - i);
      days.push({ label: `${d.getMonth() + 1}/${d.getDate()}`, key: dayKey(d), value: 0 });
    }
    const idx = new Map(days.map((d, i) => [d.key, i]));
    for (const r of runs) {
      const t = new Date(r.created_at);
      if (Number.isNaN(t.getTime())) continue;
      const i = idx.get(dayKey(t));
      if (i !== undefined) days[i].value += 1;
    }
    return days;
  }, [runs]);

  const outcomeSlices = useMemo<Slice[]>(() => {
    const m = new Map<string, number>();
    for (const r of runs) {
      const k = r.outcome || "（无结论）";
      m.set(k, (m.get(k) || 0) + 1);
    }
    return [...m.entries()]
      .sort((a, b) => b[1] - a[1])
      .map(([k, v]) => ({ label: outcomeLabel(k), title: k, value: v, color: OUTCOME_COLORS[k] || PALETTE[7] }));
  }, [runs]);

  if (err) {
    return (
      <>
        <PageHeader title="总览" description="系统全局状态" />
        <Card pad>
          <div style={{ color: "var(--ak-danger)", fontSize: 13 }}>加载失败：{err}</div>
        </Card>
      </>
    );
  }
  if (!data) {
    return (
      <>
        <PageHeader title="总览" description="系统全局状态" />
        <Card pad>
          <div className="ak-muted" style={{ fontSize: 13 }}>加载中…</div>
        </Card>
      </>
    );
  }

  const statusSlices: Slice[] = Object.entries(data.runs.by_status)
    .filter(([, v]) => v > 0)
    .sort((a, b) => b[1] - a[1])
    .map(([k, v]) => ({ label: statusLabel(k), title: k, value: v, color: STATUS_COLORS[k] || PALETTE[7] }));

  const pool = data.sandbox.pool;
  const maxActive = data.sandbox.max_active || 0;
  const recent = runs.slice(0, 6);
  const hasRuns = data.runs.total > 0;

  return (
    <>
      <PageHeader
        title="总览"
        description="Sandbox-PTS 控制台 · 沙箱与安全复现运行总览"
        live
        actions={
          <>
            <Btn size="sm" onClick={() => go?.("playground")}>
              <MessageOutlined /> 对话调试
            </Btn>
            <Btn size="sm" onClick={() => go?.("runs")}>
              <HistoryOutlined /> 运行历史
            </Btn>
          </>
        }
      />

      <div className="ak-grid ak-grid--stats ak-overview-kpis">
        <Kpi
          icon={<ContainerIcon />}
          accent="blue"
          label="活跃沙箱"
          value={data.sandbox.active}
          sub={<>{maxActive ? `并发上限 ${maxActive}` : "无并发上限"}</>}
          onClick={() => go?.("sandboxes")}
        />
        <Kpi
          icon={<ThunderboltOutlined />}
          tone={pool && pool.ready > 0 ? "ok" : undefined}
          accent="amber"
          label="预热池"
          value={pool ? `${pool.ready}/${pool.size}` : "关闭"}
          sub={pool ? `模板 ${pool.template || "默认"}` : "未启用预热池"}
          onClick={() => go?.("sandboxes")}
        />
        <Kpi
          icon={<AppstoreOutlined />}
          accent="violet"
          label="模板"
          value={data.templates.templates.length}
          sub={<>默认 <code>{data.templates.default}</code></>}
          onClick={() => go?.("templates")}
        />
        <Kpi
          icon={<ToolOutlined />}
          accent="cyan"
          label="工具库文件"
          value={data.tools.count}
          sub="只读共享给沙箱"
          onClick={() => go?.("tools")}
        />
        <Kpi
          icon={<MessageOutlined />}
          accent="green"
          label="对话调试会话"
          value={data.playground ?? 0}
          sub="历史调试会话"
          onClick={() => go?.("playground")}
        />
        <Kpi
          icon={<SafetyCertificateOutlined />}
          accent="rose"
          label="审计流水"
          value={data.audit_count ?? 0}
          sub="管理端写操作记录"
          onClick={() => go?.("audit")}
        />
      </div>

      {hasRuns ? (
      <div className="ak-split" style={{ marginTop: 12 }}>
        <Card
          title="运行状态分布"
          tone="blue"
          icon={<PieChartOutlined />}
          desc={`累计 ${data.runs.total} 条复现运行（不含对话调试与手动沙箱）`}
          extra={<Pill>{statusSlices.length} 种状态</Pill>}
        >
          <div className="ak-chart-flex">
            <ChartDonut items={statusSlices} centerValue={data.runs.total} centerLabel="运行总数" />
            <ChartLegend items={statusSlices} total={data.runs.total} />
          </div>
        </Card>

        <Card
          title="近 14 天运行量"
          tone="cyan"
          icon={<BarChartOutlined />}
          desc={runsErr ? `运行列表加载失败：${runsErr}` : "按创建时间（本地时区）统计每日新增运行"}
          extra={<Pill>{trend.reduce((s, d) => s + d.value, 0)} 次</Pill>}
        >
          <ChartColumns data={trend} height={156} />
        </Card>
      </div>
      ) : (
        <div style={{ marginTop: 12 }}>
          <Card title="开始第一次安全复现" tone="blue" icon={<ThunderboltOutlined />}>
            <div className="ak-firstrun">
              <div className="ak-firstrun-main">
              <p className="ak-firstrun-lead">
                Sandbox-PTS 会在隔离桌面中执行授权复现，并回传状态、结论与可追溯的证据。还没有运行记录时，可以从以下方式开始：
              </p>
              <ol className="ak-firstrun-steps">
                <li>在 ALKAID 中确认漏洞并发起复现任务</li>
                <li>Sandbox-PTS 启动隔离沙箱，Sandbox 助手执行复现</li>
                <li>回传状态、结论、关键截图与录屏证据</li>
              </ol>
              <div className="ak-firstrun-actions">
                <Btn variant="primary" size="sm" onClick={() => go?.("playground")}><MessageOutlined /> 打开对话调试</Btn>
                <Btn variant="outline" size="sm" onClick={() => go?.("templates")}><ToolOutlined /> 查看模板与镜像</Btn>
              </div>
              </div>
              <img
                className="ak-firstrun-art"
                src={basePath("/assets/illustrations/repro-workflow.svg")}
                alt=""
                aria-hidden="true"
              />
            </div>
          </Card>
        </div>
      )}

      <div className={hasRuns ? "ak-split" : "ak-split ak-overview-health-only"} style={{ marginTop: 12 }}>
        {hasRuns ? (
        <Card
          title="复现结果分布"
          tone="violet"
          icon={<TrophyOutlined />}
          desc="最近 300 条运行的结论构成（与左侧「运行状态分布」口径不同：这里按运行逐条计数）"
          extra={<Pill>{runs.length} 条样本</Pill>}
        >
          <div className="ak-chart-flex">
            <ChartDonut
              items={outcomeSlices}
              size={132}
              thickness={14}
              centerValue={runs.length}
              centerLabel="运行总数"
            />
            <ChartLegend items={outcomeSlices} total={runs.length} />
          </div>
        </Card>
        ) : null}

        <Card title="服务健康与容量" tone="green" icon={<DeploymentUnitOutlined />} desc="核心服务运行状态与资源容量">
          <div className="ak-stack" style={{ gap: 10 }}>
            <div style={{ display: "grid", gap: 8 }}>
              <ChartMeter
                label="活跃沙箱 / 并发上限"
                value={data.sandbox.active}
                max={maxActive || Math.max(1, data.sandbox.active)}
                text={maxActive ? `${data.sandbox.active} / ${maxActive}` : `${data.sandbox.active}（无上限）`}
                tone={maxActive && data.sandbox.active >= maxActive ? "bad" : data.sandbox.active > 0 ? "ok" : undefined}
              />
              <ChartMeter
                label="预热池就绪 / 池大小"
                value={pool?.ready ?? 0}
                max={pool?.size || 1}
                text={pool ? `${pool.ready} / ${pool.size}` : "未启用"}
                tone={pool && pool.ready > 0 ? "ok" : "warn"}
              />
            </div>
            <KV
              rows={[
                [
                  "沙箱服务",
                  <span key="p" className="ak-row" style={{ gap: 6 }}>
                    <Pill tone={data.sandbox.ok ? "ok" : "bad"}>{fmtUptime(data.sandbox.ok)}</Pill>
                  </span>,
                ],
              ]}
            />
            <details className="ak-adv ak-overview-diag">
              <summary>高级诊断信息</summary>
              <KV
                rows={[
                  [
                    "沙箱驱动",
                    <span key="p" className="ak-muted" style={{ fontSize: 12 }} title={`provider=${data.sandbox.provider || "-"}`}>
                      {data.sandbox.provider || "-"}
                    </span>,
                  ],
                  ["Docker", <Pill key="d" tone={data.sandbox.docker_ok ? "ok" : "bad"}>{data.sandbox.docker_ok ? "可连接" : "不可用"}</Pill>],
                  ["NATS", <Pill key="n" tone={data.gateway.nats_connected ? "ok" : "bad"}>{data.gateway.nats_connected ? "已连接" : "未连接"}</Pill>],
                  [
                    "Planner",
                    <span key="pl" className="ak-muted" style={{ fontSize: 12 }} title={`planner=${data.planner.planner || "-"} llm_model=${data.planner.llm_model || "-"}`}>
                      {data.planner.planner || "-"} · {data.planner.llm_model || "-"}
                    </span>,
                  ],
                  [
                    "管理密钥",
                    data.gateway.admin_key_separate ? <Pill key="k" tone="ok">独立配置</Pill> : <Pill key="k" tone="warn">共享配置</Pill>,
                  ],
                  ...(data.gateway.demo_mode ? [["Demo 模式", <Pill key="dm" tone="warn">开启</Pill>] as [string, ReactNode]] : []),
                  ["模板文件", data.templates.file ? <code key="tf">{data.templates.file}</code> : <span key="tf" className="ak-muted">内存模式</span>],
                  ["工具库路径", <code key="tl">{data.tools.host_dir || data.tools.dir || "未配置"}</code>],
                  ["挂载点", <span key="mk"><code>{data.tools.mount || "/opt/tools"}</code> <span className="ak-muted" style={{ fontSize: 12 }}>· {data.tools.count} 个文件</span></span>],
                  ["刷新", loading ? "刷新中…" : "每 15 秒自动刷新（页面可见时）"],
                ]}
              />
            </details>
          </div>
        </Card>
      </div>

      {hasRuns ? (
      <div style={{ marginTop: 12 }}>
        <Card
          title="最近运行记录"
          tone="amber"
          icon={<HistoryOutlined />}
          desc="最新 6 条复现运行；点击任意行进入运行历史查看详情"
          extra={
            <Btn size="xs" variant="ghost" onClick={() => go?.("runs")}>
              全部运行 <ArrowRightOutlined />
            </Btn>
          }
        >
          {recent.length === 0 ? (
            <Empty>暂无运行记录。ALKAID 发现漏洞并触发复现后，这里会出现运行。</Empty>
          ) : (
            <div className="ak-table-wrap">
              <table className="ak-table">
                <thead>
                  <tr>
                    <th>漏洞 / Run</th>
                    <th style={{ width: 120 }}>状态</th>
                    <th style={{ width: 110 }}>结论</th>
                    <th style={{ width: 64, textAlign: "right" }}>步数</th>
                    <th style={{ width: 130 }}>创建时间</th>
                  </tr>
                </thead>
                <tbody>
                  {recent.map((r) => (
                    <tr
                      key={r.run_id}
                      className={go ? "clickable" : undefined}
                      onClick={() => {
                        try {
                          sessionStorage.setItem("artex_admin_open_run", r.run_id);
                        } catch {
                          /* ignore */
                        }
                        go?.("runs");
                      }}
                    >
                      <td>
                        <div style={{ fontSize: 13 }}>{r.title || r.run_id}</div>
                        <div className="ak-muted ak-mono" style={{ fontSize: 11.5 }}>
                          {r.run_id}
                        </div>
                      </td>
                      <td>
                        <Pill tone={statusTone(r.status)} title={r.status}>{statusLabel(r.status)}</Pill>
                      </td>
                      <td>
                        {r.outcome ? <Pill tone={outcomeTone(r.outcome)} title={r.outcome}>{outcomeLabel(r.outcome)}</Pill> : <span className="ak-dim">—</span>}
                      </td>
                      <td style={{ textAlign: "right" }} className="ak-mono">
                        {r.steps}
                      </td>
                      <td className="ak-muted" style={{ fontSize: 12 }} title={r.created_at}>
                        {r.created_at ? fmtTime(r.created_at) : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>

      </div>
      ) : null}
    </>
  );
}
