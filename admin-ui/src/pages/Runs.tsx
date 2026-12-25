import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Drawer, Select } from "antd";
import { CloseCircleOutlined, DesktopOutlined, HistoryOutlined, OrderedListOutlined, ReloadOutlined, SearchOutlined, VideoCameraOutlined } from "../icons";
import { api, basePath, evidenceUrl } from "../api";
import type { RunDetail, RunSummary, Step } from "../types";
import { Btn, Card, DataTable, KV, PageHeader, Pill } from "../ui";
import type { Col } from "../ui";
import { actLine, fmtTime, humanizeError, outcomeLabel, outcomeTone, statusLabel, statusTone } from "../labels";

const RATES = [1, 1.5, 2, 2.5, 3];

function hostOf(u?: string): string {
  if (!u) return "";
  try {
    return new URL(u).host;
  } catch {
    return u.replace(/^https?:\/\//, "").slice(0, 40);
  }
}

/** 目标可能是字符串或 {url, ip, asset_id…} 对象，统一成可展示文本。 */
function targetText(t: unknown): string {
  if (!t) return "";
  if (typeof t === "string") return t;
  if (typeof t === "object") {
    const o = t as Record<string, unknown>;
    const v = o.url ?? o.target ?? o.host ?? o.ip ?? o.asset;
    return v ? String(v) : JSON.stringify(t);
  }
  return String(t);
}

function OutcomePill({ value }: { value?: string | null }) {
  if (!value) return <span className="ak-dim">—</span>;
  return (
    <Pill tone={outcomeTone(value)} title={value}>
      {outcomeLabel(value)}
    </Pill>
  );
}

/** 错误/摘要文案：人话优先，原始串收进二级展开。 */
function ErrorBlock({ raw }: { raw: string }) {
  const h = humanizeError(raw);
  if (!h.text) return null;
  return (
    <div>
      <div style={{ color: "var(--ak-danger)" }}>{h.text}</div>
      {h.known ? (
        <details className="ak-adv">
          <summary>查看原始错误</summary>
          <code>{h.raw}</code>
        </details>
      ) : null}
    </div>
  );
}

function StepView({ runId, step }: { runId: string; step: Step }) {
  const shot = step.screenshot?.file;
  const rawActions = (step.actions || []).map((a) => (typeof a === "string" ? a : JSON.stringify(a)));
  const lines = (step.actions || []).map((a) => actLine(a));
  return (
    <div className="ak-step">
      <div className="ak-step-head">
        <Pill>#{step.seq}</Pill>
        {step.at ? <span className="ak-muted" style={{ fontSize: 12 }} title={step.at}>{fmtTime(step.at)}</span> : null}
      </div>
      {step.thought ? <div className="ak-step-thought" style={{ whiteSpace: "pre-wrap" }}>{step.thought}</div> : null}
      {lines.length ? (
        <div className="ak-stack" style={{ gap: 4 }}>
          {lines.map((l, i) => (
            <div key={i} className="ak-mono" style={{ fontSize: 12.5, color: "var(--ak-fg)" }}>{l}</div>
          ))}
          <details className="ak-adv">
            <summary>原始动作</summary>
            <pre className="ak-pre" style={{ maxHeight: 160 }}>{rawActions.join("\n")}</pre>
          </details>
        </div>
      ) : null}
      {shot ? <img src={evidenceUrl(runId, shot)} alt={`step ${step.seq}`} style={{ width: 480, maxWidth: "100%" }} loading="lazy" /> : null}
    </div>
  );
}

export default function RunsPage({ tick }: { tick: number }) {
  const [rows, setRows] = useState<RunSummary[]>([]);
  const [err, setErr] = useState("");
  const [status, setStatus] = useState<string>("");
  const [outcome, setOutcome] = useState<string>("");
  const [template, setTemplate] = useState<string>("");
  const [query, setQuery] = useState("");
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [open, setOpen] = useState(false);
  const [detailErr, setDetailErr] = useState("");
  const [loading, setLoading] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [rate, setRate] = useState(1.5);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  useEffect(() => {
    if (videoRef.current) videoRef.current.playbackRate = rate;
  }, [rate, detail?.run_id]);

  const load = () => {
    api<RunSummary[]>("/api/admin/runs?limit=300")
      .then((d) => {
        setRows(d || []);
        setErr("");
      })
      .catch((e) => setErr(String(e?.message || e)))
      .finally(() => setLoaded(true));
  };
  useEffect(load, [tick]);

  const openRun = async (runId: string) => {
    setOpen(true);
    setDetail(null);
    setDetailErr("");
    setLoading(true);
    try {
      const d = await api<RunDetail>(`/api/admin/runs/${encodeURIComponent(runId)}`);
      setDetail(d);
    } catch (e: any) {
      setDetailErr(e.message);
    }
    setLoading(false);
  };

  // 跨页入口：从总览「最近运行记录」点进来时直接打开该运行的详情抽屉
  useEffect(() => {
    let rid = "";
    try {
      rid = sessionStorage.getItem("artex_admin_open_run") || "";
      if (rid) sessionStorage.removeItem("artex_admin_open_run");
    } catch {
      /* ignore */
    }
    if (rid) void openRun(rid);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const openControl = async (runId: string) => {
    try {
      const d = await api<{ view_url: string }>(`/api/v1/runs/${encodeURIComponent(runId)}/view-token`, {
        method: "POST",
        json: { mode: "control", ttl_s: 3600 },
      });
      window.open(basePath(d.view_url), "_blank", "noopener");
    } catch (e: any) {
      setDetailErr(e.message);
    }
  };

  const statusOptions = useMemo(() => {
    const set = new Set<string>();
    rows.forEach((r) => set.add(r.status));
    return ["", ...Array.from(set)];
  }, [rows]);

  const outcomeOptions = useMemo(() => {
    const set = new Set<string>();
    rows.forEach((r) => {
      if (r.outcome) set.add(r.outcome);
    });
    return ["", ...Array.from(set)];
  }, [rows]);

  const templateOptions = useMemo(() => {
    const set = new Set<string>();
    rows.forEach((r) => {
      if (r.template) set.add(r.template);
    });
    return ["", ...Array.from(set)];
  }, [rows]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return rows.filter((r) => {
      if (status && r.status !== status) return false;
      if (outcome && (r.outcome || "") !== outcome) return false;
      if (template && (r.template || "") !== template) return false;
      if (q) {
        const hay = `${r.run_id} ${r.title || ""} ${r.target || ""} ${r.event_id || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [rows, status, outcome, template, query]);

  const stats = useMemo(() => {
    const out: Record<string, number> = {};
    for (const r of filtered) out[r.outcome || ""] = (out[r.outcome || ""] || 0) + 1;
    return out;
  }, [filtered]);

  const cols: Col<RunSummary>[] = [
    {
      key: "run_id",
      title: "漏洞 / 运行",
      render: (r) => (
        <div>
          <div className="ak-title-clamp" title={r.title || r.run_id}>
            {r.title || r.run_id}
          </div>
          <div className="ak-muted ak-mono" style={{ fontSize: 12 }}>
            {r.run_id}
            {r.template ? ` · ${r.template}` : ""}
            {r.target ? ` · ${hostOf(r.target)}` : ""}
          </div>
        </div>
      ),
    },
    { key: "outcome", title: "结论", width: 110, render: (r) => <OutcomePill value={r.outcome} /> },
    {
      key: "created_at",
      title: "创建时间",
      width: 150,
      render: (r) => (
        <span className="ak-muted" style={{ fontSize: 12.5 }} title={r.created_at}>
          {fmtTime(r.created_at)}
        </span>
      ),
    },
    { key: "steps", title: "步数", width: 70, align: "right", render: (r) => <span className="ak-mono">{r.steps}</span> },
    {
      key: "actions",
      title: "",
      align: "right",
      width: 80,
      render: (r) => (
        <Btn size="xs" onClick={() => openRun(r.run_id)}>
          详情
        </Btn>
      ),
    },
  ];

  const rec = detail?.artifacts?.recording || detail?.result?.artifacts?.recording;
  const sumRow = detail ? rows.find((x) => x.run_id === detail.run_id) : null;
  const sumRaw = detail?.result?.summary ? String(detail.result.summary) : "";
  const sumIsErr = Boolean(detail && (detail.outcome === "error" || detail.outcome === "timeout" || /protocol error|unknown key|Traceback|Exception/i.test(sumRaw)));
  const delivered = detail ? Boolean(detail.delivered ?? (detail.status === "delivered" || detail.status === "completed" || sumRow?.delivered)) : false;

  const kvRows: [ReactNode, ReactNode][] = detail
    ? [
        ["run_id", <code key="r">{detail.run_id}</code>],
        ["状态", <Pill key="s" tone={statusTone(detail.status)} title={`status=${detail.status}`}>{statusLabel(detail.status)}</Pill>],
        ["结论", <OutcomePill key="o" value={detail.outcome} />],
        ["回传", delivered ? <Pill key="dv" title="流程结束后已把结论与证据回传给 ALKAID">已回传</Pill> : <span key="dv" className="ak-dim">未回传</span>],
        ["模板", String(detail.policy?.template ?? "-")],
        ["目标", targetText(detail.target) ? <code key="tg">{targetText(detail.target)}</code> : <span key="tg" className="ak-dim">—</span>],
        ["沙箱", <code key="sb">{detail.sandbox?.id || "-"}</code>],
        ["创建", <span key="c" className="ak-muted" title={detail.created_at}>{fmtTime(detail.created_at)}</span>],
        ["更新", <span key="u" className="ak-muted" title={detail.updated_at}>{fmtTime(detail.updated_at)}</span>],
      ]
    : [];
  if (sumRaw) kvRows.push(["摘要", sumIsErr ? <ErrorBlock key="sum" raw={sumRaw} /> : <span key="sum">{sumRaw}</span>]);
  if (detail?.error) kvRows.push(["错误", <ErrorBlock key="e" raw={String(detail.error)} />]);

  return (
    <>
      <PageHeader
        title="运行历史"
        description="复现运行记录（不含对话调试会话与手动沙箱）；点击「详情」查看每一步截图、录屏与回传结论"
        actions={
          <Btn size="sm" onClick={load}>
            <ReloadOutlined /> 刷新
          </Btn>
        }
      />
      {err ? (
        <Card pad>
          <span style={{ color: "var(--ak-danger)", fontSize: 13 }}>加载失败：{err}</span>
        </Card>
      ) : null}

      <Card
        title="运行列表"
        icon={<HistoryOutlined />}
        desc="按状态、结论、模板与关键词筛选"
        extra={
          <span className="ak-row" style={{ gap: 6 }}>
            <Pill>{filtered.length} / {rows.length} 条</Pill>
            {["reproduced", "inconclusive", "error", "not_reproduced", "timeout"].map((k) =>
              stats[k] ? (
                <Pill key={k} tone={outcomeTone(k)} title={k}>
                  {outcomeLabel(k)} {stats[k]}
                </Pill>
              ) : null,
            )}
          </span>
        }
      >
        <div className="ak-toolbar" style={{ marginBottom: 10 }}>
          <span className="ak-searchbox" style={{ width: 260, maxWidth: "100%" }}>
            <SearchOutlined />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索 run_id / 漏洞标题 / 目标"
              aria-label="搜索运行记录"
            />
          </span>
          <Select
            value={status}
            onChange={setStatus}
            style={{ width: 150 }}
            options={statusOptions.map((s) => ({ value: s, label: s ? `${statusLabel(s)}（${s}）` : "全部状态" }))}
          />
          <Select
            value={outcome}
            onChange={setOutcome}
            style={{ width: 170 }}
            options={outcomeOptions.map((s) => ({ value: s, label: s ? `${outcomeLabel(s)}（${s}）` : "全部结论" }))}
          />
          <Select
            value={template}
            onChange={setTemplate}
            style={{ width: 150 }}
            options={templateOptions.map((s) => ({ value: s, label: s || "全部模板" }))}
          />
          {status || outcome || template || query ? (
            <Btn
              size="xs"
              variant="ghost"
              onClick={() => {
                setStatus("");
                setOutcome("");
                setTemplate("");
                setQuery("");
              }}
            >
              <CloseCircleOutlined /> 清除筛选
            </Btn>
          ) : null}
        </div>
        <DataTable<RunSummary>
          columns={cols}
          rows={filtered}
          rowKey={(r) => r.run_id}
          pageSize={15}
          loading={!loaded && !err}
          empty="暂无运行记录"
        />
      </Card>

      <Drawer
        open={open}
        onClose={() => setOpen(false)}
        width="min(1100px, 92vw)"
        title={detail ? detail.vulnerability?.title || detail.run_id : "运行详情"}
        extra={
          detail ? (
            <span className="ak-row" style={{ gap: 8 }}>
              <OutcomePill value={detail.outcome} />
              {detail.sandbox?.id && detail.sandbox_live ? (
                <Btn size="xs" title="在新窗口打开可操控桌面（鼠标键盘操作，最长 1 小时，不超过沙箱剩余寿命）" onClick={() => openControl(detail.run_id)}>
                  <DesktopOutlined /> 控制桌面
                </Btn>
              ) : null}
            </span>
          ) : null
        }
      >
        {detailErr ? <div style={{ color: "var(--ak-danger)", fontSize: 13 }}>加载失败：{detailErr}</div> : null}
        {loading ? <div className="ak-muted" style={{ fontSize: 13 }}>加载中…</div> : null}
        {detail ? (
          <div className="ak-stack" style={{ gap: 14 }}>
            <Card pad>
              <KV rows={kvRows} />
            </Card>

            {rec && rec.file ? (
              <Card
                title="录屏回放"
                icon={<VideoCameraOutlined />}
                desc={
                  <>
                    {rec.duration_s ?? "?"}s · {((rec.bytes || 0) / 1048576).toFixed(1)} MB · {rec.fps ?? "?"} fps · sha256 {String(rec.sha256 || "").slice(0, 12)}…
                  </>
                }
                extra={
                  <span className="ak-row" style={{ gap: 2 }} role="group" aria-label="录屏回放倍速">
                    {RATES.map((r) => (
                      <button
                        key={r}
                        type="button"
                        className={rate === r ? "ak-pgbtn on" : "ak-pgbtn"}
                        aria-pressed={rate === r}
                        title={`${r} 倍速`}
                        onClick={() => setRate(r)}
                      >
                        {r}x
                      </button>
                    ))}
                  </span>
                }
              >
                <video
                  key={detail.run_id}
                  ref={videoRef}
                  controls
                  src={evidenceUrl(detail.run_id, rec.file)}
                  style={{ width: "100%", maxHeight: 460, background: "#000", border: "1px solid var(--ak-border)" }}
                  onLoadedMetadata={(e) => {
                    e.currentTarget.playbackRate = rate;
                  }}
                />
              </Card>
            ) : null}

            <Card title={`步骤时间线（${detail.steps.length}）`} icon={<OrderedListOutlined />}>
              {detail.steps.length ? (
                <div
                  style={{
                    display: "flex",
                    flexDirection: "column",
                    gap: 8,
                    maxHeight: 720,
                    overflowY: "auto",
                    paddingRight: 4,
                    contentVisibility: "auto",
                  }}
                >
                  {detail.steps.map((s) => (
                    <StepView key={s.seq} runId={detail.run_id} step={s} />
                  ))}
                </div>
              ) : (
                <div className="ak-muted" style={{ fontSize: 13 }}>无可展示步骤。</div>
              )}
            </Card>
          </div>
        ) : null}
      </Drawer>
    </>
  );
}
