import { useEffect, useMemo, useState } from "react";
import { AuditOutlined, CloseCircleOutlined, ReloadOutlined, RightOutlined, SearchOutlined } from "../icons";
import { api } from "../api";
import type { AuditEntry } from "../types";
import { Btn, Card, DataTable, PageHeader, Pill } from "../ui";
import type { Col } from "../ui";
import { actionLabel, fmtTime, fmtTtl } from "../labels";

const DETAIL_KEY_LABEL: Record<string, string> = {
  session: "会话",
  template: "模板",
  group: "分组",
  egress: "联网",
  ttl_s: "保留",
  sandbox_id: "沙箱",
  reclaimed: "回收",
  chars: "字数",
  name: "名称",
  image: "镜像",
  path: "路径",
  dir: "目录",
  run_id: "运行",
  default: "默认模板",
  count: "数量",
  description: "说明",
  size: "大小",
  executable: "可执行",
  mode: "权限",
  sha256: "SHA-256",
  model: "模型",
  model_from: "原配置",
  model_to: "新配置",
};

const ACTION_TONE: Record<string, "ok" | "warn" | "bad" | "blue" | "plain"> = {
  "playground.create": "blue",
  "playground.message": "blue",
  "playground.stop": "warn",
  "playground.patch": "blue",
  "sandbox.create": "ok",
  "sandbox.renew": "ok",
  "sandbox.delete": "bad",
  "template.put": "blue",
  "template.default": "ok",
  "template.delete": "bad",
  "tools.upload": "ok",
  "tools.delete": "bad",
};

function actionTone(a: string): "ok" | "warn" | "bad" | "blue" | "plain" {
  return ACTION_TONE[a] || "plain";
}

function detailText(d: unknown): string {
  if (d === null || d === undefined) return "";
  if (typeof d === "string") return d;
  try {
    return JSON.stringify(d);
  } catch {
    return String(d);
  }
}

function detailValue(key: string, v: unknown): string {
  if (key === "egress") return v ? "允许联网" : "仅内网";
  if (key === "ttl_s") return fmtTtl(v as number);
  if (key === "group") return v ? String(v) : "未分组";
  if (Array.isArray(v)) return v.length ? v.join("、") : "无";
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "是" : "否";
  if (key === "sha256") {
    const s = String(v);
    return s.length > 20 ? `${s.slice(0, 12)}…` : s;
  }
  if (key === "size") {
    const n = Number(v);
    if (Number.isFinite(n)) {
      if (n >= 1048576) return `${(n / 1048576).toFixed(1)} MB`;
      if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
      return `${n} B`;
    }
  }
  return String(v);
}

/** 把审计详情渲染成一句可读摘要（字段 → 中文标签 + 值），原始 JSON 收进二级展开。 */
function detailSummary(d: unknown): string {
  if (d === null || d === undefined || d === "") return "";
  if (typeof d !== "object" || Array.isArray(d)) return detailText(d);
  const parts = Object.entries(d as Record<string, unknown>).map(([k, v]) => `${DETAIL_KEY_LABEL[k] || k} ${detailValue(k, v)}`);
  return parts.join(" · ");
}

export default function AuditPage({ tick }: { tick: number }) {
  const [rows, setRows] = useState<AuditEntry[]>([]);
  const [err, setErr] = useState("");
  const [query, setQuery] = useState("");
  const [action, setAction] = useState("");
  const [actor, setActor] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [view, setView] = useState<"flat" | "group">("flat");
  const [openGroups, setOpenGroups] = useState<Set<string>>(new Set());

  const load = () => {
    api<AuditEntry[]>("/api/admin/audit?limit=500")
      .then((d) => {
        setRows(d || []);
        setErr("");
      })
      .catch((e) => setErr(String(e?.message || e)))
      .finally(() => setLoaded(true));
  };

  useEffect(load, [tick]);

  const actionOptions = useMemo(() => {
    const m = new Map<string, number>();
    rows.forEach((r) => m.set(r.action, (m.get(r.action) || 0) + 1));
    return [...m.entries()].sort((a, b) => b[1] - a[1]).map(([k, v]) => ({ value: k, count: v }));
  }, [rows]);

  const actorOptions = useMemo(() => {
    const s = new Set<string>();
    rows.forEach((r) => s.add(r.actor));
    return Array.from(s);
  }, [rows]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return rows.filter((r) => {
      if (action && r.action !== action) return false;
      if (actor && r.actor !== actor) return false;
      if (q) {
        const hay = `${r.id} ${r.actor} ${r.action} ${r.ts} ${detailText(r.detail)}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [rows, query, action, actor]);

  // 按会话聚合：同一 session / sandbox 的写操作按时间倒序归成一条时间线
  const groups = useMemo(() => {
    const m = new Map<string, { key: string; label: string; rows: AuditEntry[] }>();
    for (const r of filtered) {
      const d = r.detail && typeof r.detail === "object" && !Array.isArray(r.detail) ? (r.detail as Record<string, unknown>) : {};
      const sid = typeof d.session === "string" ? d.session : "";
      const sbx = typeof d.sandbox_id === "string" ? d.sandbox_id : "";
      const key = sid || sbx || "other";
      const label = sid ? `会话 ${sid}` : sbx ? `沙箱 ${sbx}` : "其他操作";
      const g = m.get(key) || { key, label, rows: [] as AuditEntry[] };
      g.rows.push(r);
      m.set(key, g);
    }
    return [...m.values()]
      .map((g) => ({ ...g, rows: g.rows.sort((a, b) => b.id - a.id) }))
      .sort((a, b) => (b.rows[0]?.id || 0) - (a.rows[0]?.id || 0));
  }, [filtered]);

  const toggleGroup = (key: string) =>
    setOpenGroups((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  const cols: Col<AuditEntry>[] = [
    { key: "id", title: "#", width: 64, render: (r) => <span className="ak-muted ak-mono">{r.id}</span> },
    {
      key: "ts",
      title: "时间",
      width: 150,
      render: (r) => (
        <span className="ak-muted" style={{ fontSize: 12.5 }} title={r.ts}>
          {fmtTime(r.ts)}
        </span>
      ),
    },
    {
      key: "actor",
      title: "操作者",
      width: 110,
      render: (r) => <Pill>{r.actor}</Pill>,
    },
    {
      key: "action",
      title: "动作",
      width: 170,
      render: (r) => (
        <Pill tone={actionTone(r.action)} title={r.action}>
          {actionLabel(r.action)}
        </Pill>
      ),
    },
    {
      key: "detail",
      title: "详情",
      render: (r) =>
        r.detail ? (
          <div>
            <div className="ak-detail-line">{detailSummary(r.detail)}</div>
            <details className="ak-adv">
              <summary>查看原始数据</summary>
              <code style={{ whiteSpace: "pre-wrap", wordBreak: "break-all" }}>{detailText(r.detail)}</code>
            </details>
          </div>
        ) : (
          <span className="ak-dim">—</span>
        ),
    },
  ];

  return (
    <>
      <PageHeader
        title="审计"
        description="管理端写操作流水（模板修改、工具上传/删除、沙箱新建/续期/销毁、对话调试等）"
        actions={
          <>
            <Pill>{filtered.length} / {rows.length} 条</Pill>
            <Btn size="sm" onClick={load}>
              <ReloadOutlined /> 刷新
            </Btn>
          </>
        }
      />
      {err ? (
        <Card pad>
          <span style={{ color: "var(--ak-danger)", fontSize: 13 }}>加载失败：{err}</span>
        </Card>
      ) : null}

      <Card
        title="审计记录"
        icon={<AuditOutlined />}
        desc="按动作、操作者与关键词筛选（关键词同时匹配详情内容）；点下方常用动作可快速筛选"
        extra={
          <span className="ak-row" style={{ gap: 8, flexWrap: "wrap", justifyContent: "flex-end" }}>
            <span className="ak-seg" role="group" aria-label="审计视图">
              <button type="button" className={view === "flat" ? "on" : ""} aria-pressed={view === "flat"} onClick={() => setView("flat")}>
                按记录
              </button>
              <button type="button" className={view === "group" ? "on" : ""} aria-pressed={view === "group"} onClick={() => setView("group")}>
                按会话聚合
              </button>
            </span>
            {actionOptions.slice(0, 6).map((a) => (
              <button
                key={a.value}
                type="button"
                className={action === a.value ? "ak-chipbtn on" : "ak-chipbtn"}
                title={`按动作筛选：${a.value}`}
                onClick={() => setAction(action === a.value ? "" : a.value)}
              >
                <Pill tone={actionTone(a.value)}>
                  {actionLabel(a.value)} {a.count}
                </Pill>
              </button>
            ))}
          </span>
        }
      >
        <div className="ak-toolbar" style={{ marginBottom: 10 }}>
          <span className="ak-searchbox" style={{ width: 260, maxWidth: "100%" }}>
            <SearchOutlined />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜索操作者 / 动作 / 详情关键字"
              aria-label="搜索审计记录"
            />
          </span>
          <select className="ak-select" style={{ width: 190, padding: "0 8px" }} value={action} onChange={(e) => setAction(e.target.value)} aria-label="按动作筛选">
            <option value="">全部动作</option>
            {actionOptions.map((a) => (
              <option key={a.value} value={a.value}>
                {actionLabel(a.value)}（{a.value}）· {a.count}
              </option>
            ))}
          </select>
          <select className="ak-select" style={{ width: 160, padding: "0 8px" }} value={actor} onChange={(e) => setActor(e.target.value)} aria-label="按操作者筛选">
            <option value="">全部操作者</option>
            {actorOptions.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>
          {query || action || actor ? (
            <Btn
              size="xs"
              variant="ghost"
              onClick={() => {
                setQuery("");
                setAction("");
                setActor("");
              }}
            >
              <CloseCircleOutlined /> 清除筛选
            </Btn>
          ) : null}
        </div>
        {view === "group" ? (
          groups.length === 0 ? (
            <div className="ak-empty">暂无审计记录</div>
          ) : (
            <div className="ak-audit-groups">
              {groups.map((g) => {
                const open = openGroups.has(g.key);
                return (
                  <div className="ak-audit-group" key={g.key}>
                    <button
                      type="button"
                      className="ak-audit-group-head"
                      aria-expanded={open}
                      onClick={() => toggleGroup(g.key)}
                    >
                      <span className={open ? "ak-caret open" : "ak-caret"}>
                        <RightOutlined />
                      </span>
                      <b>{g.label}</b>
                      <span className="ak-muted">{g.rows.length} 条 · 最近 {fmtTime(g.rows[0]?.ts)}</span>
                      <span className="ak-row" style={{ gap: 4, marginLeft: "auto" }}>
                        {[...new Set(g.rows.map((r) => r.action))].slice(0, 4).map((a) => (
                          <Pill key={a} tone={actionTone(a)} title={a}>
                            {actionLabel(a)}
                          </Pill>
                        ))}
                      </span>
                    </button>
                    {open ? (
                      <div className="ak-audit-tl">
                        {g.rows.map((r) => (
                          <div className="ak-audit-item" key={r.id}>
                            <span className="ak-audit-time" title={r.ts}>{fmtTime(r.ts)}</span>
                            <Pill tone={actionTone(r.action)} title={r.action}>{actionLabel(r.action)}</Pill>
                            <span className="ak-detail-line">{detailSummary(r.detail) || "—"}</span>
                            <span className="ak-muted" style={{ fontSize: 12 }}>#{r.id} · {r.actor}</span>
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </div>
                );
              })}
            </div>
          )
        ) : (
          <DataTable<AuditEntry>
            columns={cols}
            rows={filtered}
            rowKey={(r) => String(r.id)}
            pageSize={20}
            loading={!loaded && !err}
            empty="暂无审计记录"
          />
        )}
      </Card>
    </>
  );
}
