import { useEffect, useMemo, useState } from "react";
import { App as AntApp, Checkbox, Form, Modal, Popconfirm, Select } from "antd";
import {
  CloudServerOutlined,
  DashboardOutlined,
  DeleteOutlined,
  DesktopOutlined,
  HddOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  ThunderboltOutlined,
} from "../icons";
import { api, basePath } from "../api";
import type { Overview, Sandbox, TemplatesResp } from "../types";
import { Btn, Card, DataTable, PageHeader, Pill } from "../ui";
import type { Col } from "../ui";
import { ChartMeter } from "../components/Charts";

function fmtRemain(expires: number, nowMs: number): string {
  if (!expires) return "-";
  const s = Math.round(expires - nowMs / 1000);
  if (s <= 0) return "已过期";
  if (s >= 3600) return `${Math.floor(s / 3600)}时${Math.floor((s % 3600) / 60)}分`;
  return `${Math.floor(s / 60)}分${String(s % 60).padStart(2, "0")}秒`;
}

const OWNER_LABEL: Record<string, string> = { manual: "手动创建", playground: "对话调试", pool: "预热池", run: "复现运行" };

function statusPill(r: Sandbox) {
  if (r.pooled) return <Pill tone="blue">预热池空闲</Pill>;
  // 预热的沙箱领取后是 running，按需冷启的沙箱在容器启动后仍是 created —— 对操作员都是「运行中」
  if (r.status === "running" || r.status === "created") return <Pill tone="ok">运行中</Pill>;
  if (r.status === "exited" || r.status === "stopped" || r.status === "dead") return <Pill>已停止</Pill>;
  return <Pill>{r.status}</Pill>;
}

export default function SandboxesPage({ tick }: { tick: number }) {
  const { message } = AntApp.useApp();
  const [list, setList] = useState<Sandbox[]>([]);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [err, setErr] = useState("");
  const [now, setNow] = useState(Date.now());
  const [stats, setStats] = useState(false);
  const [query, setQuery] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [templates, setTemplates] = useState<TemplatesResp | null>(null);
  const [form, setForm] = useState<{ template: string; ttl: number; open: boolean }>({ template: "", ttl: 604800, open: true });
  const [creating, setCreating] = useState(false);

  const load = () => {
    api<Sandbox[]>(`/api/admin/sandboxes${stats ? "?stats=1" : ""}`)
      .then((d) => {
        setList(d || []);
        setErr("");
      })
      .catch((e) => setErr(String(e?.message || e)));
    api<Overview>("/api/admin/overview")
      .then((d) => setOverview(d))
      .catch(() => undefined);
  };

  useEffect(load, [tick, stats]);
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  useEffect(() => {
    if (!createOpen) return;
    api<TemplatesResp>("/api/admin/templates")
      .then((d) => {
        setTemplates(d);
        setForm((f) => ({ ...f, template: f.template || d.default }));
      })
      .catch(() => undefined);
  }, [createOpen]);

  // 跨页入口：带模板名跳转过来时自动打开新建沙箱弹窗并预选模板
  useEffect(() => {
    let pre = "";
    try {
      pre = sessionStorage.getItem("artex_sbx_template") || "";
      if (pre) sessionStorage.removeItem("artex_sbx_template");
    } catch {
      /* ignore */
    }
    if (pre) {
      setForm((f) => ({ ...f, template: pre }));
      setCreateOpen(true);
    }
  }, []);

  const openDesktop = async (runId: string) => {
    try {
      // Admin sandbox management is an operator surface: open the controllable
      // desktop (x11vnc control endpoint :6080), not a read-only share token.
      // Run history and the chat side pane intentionally remain read-only.
      const d = await api<{ view_url: string }>(`/api/v1/runs/${encodeURIComponent(runId)}/view-token`, {
        method: "POST",
        json: { mode: "control", ttl_s: 3600 },
      });
      window.open(basePath(d.view_url), "_blank", "noopener");
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const renew = async (id: string) => {
    try {
      await api(`/api/admin/sandboxes/${encodeURIComponent(id)}/renew`, { method: "POST", json: {} });
      message.success("已续期 7 天");
      load();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const destroy = async (id: string) => {
    try {
      await api(`/api/admin/sandboxes/${encodeURIComponent(id)}`, { method: "DELETE" });
      message.success("已销毁");
      load();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const createSandbox = async () => {
    setCreating(true);
    try {
      const d = await api<{ run_id: string; sandbox_id: string; template?: string }>("/api/admin/sandboxes", {
        method: "POST",
        json: { template: form.template || undefined, ttl_s: form.ttl },
      });
      message.success(`已创建沙箱 ${d.sandbox_id}`);
      setCreateOpen(false);
      load();
      if (form.open && d.run_id) {
        try {
          await openDesktop(d.run_id);
        } catch {
          /* 手动打开即可 */
        }
      }
    } catch (e: any) {
      message.error(e.message);
    }
    setCreating(false);
  };

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return list;
    return list.filter((r) => `${r.sandbox_id} ${r.run_id || ""} ${r.template || ""} ${r.image || ""} ${r.owner || ""} ${r.status}`.toLowerCase().includes(q));
  }, [list, query]);

  const cols: Col<Sandbox>[] = [
    {
      key: "sandbox_id",
      title: "沙箱",
      width: 158,
      render: (r) => (
        <div>
          <code>{r.sandbox_id}</code>
          {r.pooled ? <div className="ak-muted" style={{ fontSize: 11 }}>预热池空闲</div> : null}
        </div>
      ),
    },
    {
      key: "run_id",
      title: "运行 / 归属",
      width: 135,
      render: (r) => (
        <div>
          <div className="ak-mono ak-sbx-nowrap" style={{ fontSize: 12 }}>{r.run_id || "-"}</div>
          <div className="ak-muted" style={{ fontSize: 11 }}>{OWNER_LABEL[r.owner || ""] || r.owner || "—"}</div>
        </div>
      ),
    },
    {
      key: "template",
      title: "模板 / 镜像",
      width: 160,
      render: (r) => (
        <div>
          <div>{r.template || "-"}</div>
          <div className="ak-muted ak-sbx-nowrap" style={{ fontSize: 11.5 }}>{r.image || "-"}</div>
        </div>
      ),
    },
    { key: "status", title: "状态", width: 86, render: (r) => statusPill(r) },
    ...(stats
      ? [
          {
            key: "stats",
            title: "CPU / 内存",
            width: 170,
            render: (r: Sandbox) =>
              r.cpu_pct == null ? (
                <span className="ak-dim">—</span>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 4, minWidth: 120 }}>
                  <div className="ak-meter-top" style={{ fontSize: 11 }}>
                    <span>CPU</span>
                    <b>{r.cpu_pct}%</b>
                  </div>
                  <div className="ak-meter-track">
                    <div
                      className={`ak-meter-fill ${r.cpu_pct > 85 ? "bad" : r.cpu_pct > 55 ? "warn" : "ok"}`}
                      style={{ width: `${Math.min(100, r.cpu_pct)}%` }}
                    />
                  </div>
                  <div className="ak-meter-top" style={{ fontSize: 11 }}>
                    <span>内存</span>
                    <b>{r.mem_mb} MB</b>
                  </div>
                </div>
              ),
          } as Col<Sandbox>,
        ]
      : []),
    {
      key: "remain",
      title: "剩余",
      width: 100,
      render: (r) => <span className="ak-muted ak-sbx-nowrap" style={{ fontVariantNumeric: "tabular-nums" }}>{fmtRemain(r.expires_at, now)}</span>,
    },
    {
      key: "actions",
      title: "操作",
      align: "right",
      width: 250,
      render: (r) => (
        <span className="ak-row ak-sbx-actions" style={{ gap: 6, justifyContent: "flex-end" }}>
          {r.run_id && !r.pooled ? (
            <Btn size="xs" title="在新窗口打开可操控桌面（鼠标键盘操作，最长 1 小时）" onClick={() => openDesktop(r.run_id)}>
              <DesktopOutlined /> 控制桌面
            </Btn>
          ) : null}
          {!r.pooled ? (
            <Btn size="xs" title="续期：把有效期重置为 7 天" onClick={() => renew(r.sandbox_id)}>
              <ThunderboltOutlined /> 续期
            </Btn>
          ) : null}
          <Popconfirm
            title={`销毁沙箱 ${r.sandbox_id}？`}
            description={r.pooled ? "销毁后预热池会自动补建" : "沙箱内未保存的桌面状态会丢失"}
            okText="销毁"
            cancelText="取消"
            okButtonProps={{ danger: true }}
            onConfirm={() => destroy(r.sandbox_id)}
          >
            <Btn size="xs" variant="danger">
              <DeleteOutlined /> 销毁
            </Btn>
          </Popconfirm>
        </span>
      ),
    },
  ];

  const pool = overview?.sandbox.pool;
  const maxActive = overview?.sandbox.max_active || 0;
  const activeCount = list.filter((s) => !s.pooled).length;
  const pooledCount = list.filter((s) => s.pooled).length;

  return (
    <>
      <PageHeader
        title="沙箱实例"
        description="管理复现、对话调试与手动创建的沙箱。默认保留 7 天，可续期、销毁或打开可操控桌面（仅当前登录会话，最长 1 小时）。"
        actions={
          <>
            <Checkbox checked={stats} onChange={(e) => setStats(e.target.checked)}>
              显示资源占用
            </Checkbox>
            <Btn size="sm" onClick={load}>
              <ReloadOutlined /> 刷新
            </Btn>
            <Btn size="sm" variant="primary" onClick={() => setCreateOpen(true)}>
              <PlusOutlined /> 新建沙箱
            </Btn>
          </>
        }
      />
      {err ? (
        <Card pad>
          <span style={{ color: "var(--ak-danger)", fontSize: 13 }}>加载失败：{err}</span>
        </Card>
      ) : null}

      <div className="ak-split ak-sbx-split">
        <Card
          title="沙箱列表"
          icon={<HddOutlined />}
          desc="包括复现、对话调试和手动创建的沙箱；预热池的空闲实例不占用并发名额"
          extra={
            <Pill>
              {filtered.length} / {list.length} 个
            </Pill>
          }
        >
          <div className="ak-toolbar" style={{ marginBottom: 8 }}>
            <span className="ak-searchbox" style={{ width: 280, maxWidth: "100%" }}>
              <SearchOutlined />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索沙箱、运行或模板"
                aria-label="过滤沙箱"
              />
            </span>
            <span className="ak-chart-note">实时剩余时间每秒刷新</span>
          </div>
          <DataTable<Sandbox>
            columns={cols}
            rows={filtered}
            rowKey={(r) => r.sandbox_id}
            pageSize={10}
            loading={!overview && !err}
            empty={query.trim() ? "没有匹配的沙箱" : "当前没有活跃沙箱，点击右上角「新建沙箱」启动一台"}
          />
        </Card>

        <div className="ak-stack">
          <Card title="容量水位" icon={<DashboardOutlined />} desc="每 15 秒自动刷新">
            <div className="ak-stack" style={{ gap: 12 }}>
              <ChartMeter
                label="活跃沙箱 / 并发上限"
                value={activeCount}
                max={maxActive || Math.max(1, activeCount)}
                text={maxActive ? `${activeCount} / ${maxActive}` : `${activeCount}（无上限）`}
                tone={maxActive && activeCount >= maxActive ? "bad" : activeCount > 0 ? "ok" : undefined}
              />
              <ChartMeter
                label="预热池就绪 / 池大小"
                value={pool?.ready ?? pooledCount}
                max={pool?.size || Math.max(1, pooledCount)}
                text={pool ? `${pool.ready} / ${pool.size}` : pooledCount ? `${pooledCount}` : "未启用"}
                tone={pool && pool.ready > 0 ? "ok" : "warn"}
              />
              <div className="ak-row" style={{ gap: 8 }}>
                <Pill tone="ok">
                  <CloudServerOutlined /> 列表运行中 {activeCount}
                </Pill>
                <Pill tone="blue">预热池空闲 {pool?.ready ?? pooledCount}</Pill>
              </div>
              <div className="ak-chart-note">
                新建沙箱会优先使用预热实例；并发名额已满时，系统会回收空闲最久的沙箱腾出位置。新实例通常在 10–30 秒内就绪。
              </div>
            </div>
          </Card>
        </div>
      </div>

      <Modal
        open={createOpen}
        title="新建沙箱"
        onCancel={() => setCreateOpen(false)}
        onOk={createSandbox}
        okText={creating ? "创建中…" : "创建沙箱"}
        cancelText="取消"
        confirmLoading={creating}
        destroyOnClose
      >
        <Form layout="vertical" style={{ marginTop: 8 }}>
          <Form.Item label="模板" required>
            <Select
              value={form.template || undefined}
              onChange={(v) => setForm((f) => ({ ...f, template: v }))}
              placeholder="选择模板"
              options={(templates?.templates || []).map((t) => ({
                value: t.name,
                label: `${t.name}${t.name === templates?.default ? "（默认）" : ""} · ${t.image}`,
              }))}
              style={{ width: "100%" }}
            />
          </Form.Item>
          <Form.Item label="存活时长（TTL）" required>
            <Select
              value={form.ttl}
              onChange={(v) => setForm((f) => ({ ...f, ttl: v }))}
              options={[
                { value: 600, label: "10 分钟（临时查看）" },
                { value: 3600, label: "1 小时" },
                { value: 86400, label: "1 天" },
                { value: 604800, label: "7 天（默认）" },
              ]}
              style={{ width: "100%" }}
            />
          </Form.Item>
          <Form.Item label="选项">
            <Checkbox checked={form.open} onChange={(e) => setForm((f) => ({ ...f, open: e.target.checked }))}>
              创建后自动在新窗口打开控制桌面（可操作鼠标键盘）
            </Checkbox>
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
