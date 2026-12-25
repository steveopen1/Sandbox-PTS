import { useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { App as AntApp } from "antd";
import {
  AppstoreAddOutlined,
  AppstoreOutlined,
  AuditOutlined,
  CheckCircleFilled,
  HddOutlined,
  HistoryOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MessageOutlined,
  ReloadOutlined,
  SafetyCertificateOutlined,
  ThunderboltOutlined,
  ToolOutlined,
  ContainerIcon,
} from "./icons";
import { api, homePath, isSso, setSso } from "./api";
import Backdrop from "./shell/Backdrop";
import BrandMark from "./components/BrandMark";
import { Btn, Card, PageHeader } from "./ui";
import OverviewPage from "./pages/Overview";
import TemplatesPage from "./pages/Templates";
import ToolsPage from "./pages/Tools";
import SandboxesPage from "./pages/Sandboxes";
import RunsPage from "./pages/Runs";
import PlaygroundPage from "./pages/Playground";
import AuditPage from "./pages/Audit";

interface RouteDef {
  key: string;
  label: string;
  icon: ReactNode;
  /** 沉浸式页面：主面板去掉内边距与滚动，由页面自己占满（对话调试）。 */
  fill?: boolean;
  render: (tick: number, go: (key: string) => void) => ReactNode;
}

interface ModuleDef {
  id: string;
  label: string;
  icon: ReactNode;
  items: RouteDef[];
}

// 对齐 ALKAID 的外壳：顶部全局模块（工作台 / 沙箱平台 / 运行与调试 / 安全审计），
// 进入模块后左侧是本模块的局部导航（模块栏）。
const MODULES: ModuleDef[] = [
  {
    id: "workbench",
    label: "工作台",
    icon: <AppstoreOutlined />,
    items: [{ key: "overview", label: "总览", icon: <AppstoreOutlined />, render: (t, go) => <OverviewPage tick={t} go={go} /> }],
  },
  {
    id: "platform",
    label: "沙箱平台",
    icon: <ContainerIcon />,
    items: [
      { key: "templates", label: "模板 / 镜像", icon: <AppstoreAddOutlined />, render: (t, go) => <TemplatesPage tick={t} go={go} /> },
      { key: "tools", label: "工具与字典", icon: <ToolOutlined />, render: (t) => <ToolsPage tick={t} /> },
      { key: "sandboxes", label: "沙箱实例", icon: <HddOutlined />, render: (t) => <SandboxesPage tick={t} /> },
    ],
  },
  {
    id: "ops",
    label: "运行与调试",
    icon: <ThunderboltOutlined />,
    items: [
      { key: "runs", label: "运行历史", icon: <HistoryOutlined />, render: (t) => <RunsPage tick={t} /> },
      { key: "playground", label: "对话调试", icon: <MessageOutlined />, fill: true, render: (t) => <PlaygroundPage tick={t} /> },
    ],
  },
  {
    id: "audit",
    label: "安全审计",
    icon: <SafetyCertificateOutlined />,
    items: [{ key: "audit", label: "审计", icon: <AuditOutlined />, render: (t) => <AuditPage tick={t} /> }],
  },
];

const PAGE_STORAGE = "artex_admin_page";
const RAIL_STORAGE = "artex_admin_rail_collapsed";

export default function App() {
  // 登录态完全沿用 ALKAID（cookie alkaid_token）：探测一次接口 200 即进入，401 则提示去 ALKAID 登录。
  const [auth, setAuth] = useState<"probing" | "ok" | "anon" | "error">("probing");
  const [authError, setAuthError] = useState("");
  const [embedded] = useState<boolean>(() => {
    try {
      return window.self !== window.top;
    } catch {
      return true;
    }
  });
  const [tick, setTick] = useState(0);
  const [spinning, setSpinning] = useState(false);
  const [page, setPage] = useState<string>(() => localStorage.getItem(PAGE_STORAGE) || "overview");
  const [collapsed, setCollapsed] = useState<boolean>(() => localStorage.getItem(RAIL_STORAGE) === "1");

  // Keep every way of toggling the rail (buttons and Ctrl+B) on the same
  // persisted state; otherwise a refresh expands/collapses against the click.
  const updateRailCollapsed = (next: boolean | ((current: boolean) => boolean)) => {
    setCollapsed((current) => {
      const value = typeof next === "function" ? next(current) : next;
      try {
        localStorage.setItem(RAIL_STORAGE, value ? "1" : "0");
      } catch {
        /* ignore */
      }
      return value;
    });
  };

  const refreshNow = () => {
    setTick((n) => n + 1);
    setSpinning(true);
    window.setTimeout(() => setSpinning(false), 800);
  };

  useEffect(() => {
    let alive = true;
    api("/api/admin/overview")
      .then(() => {
        if (!alive) return;
        setAuthError("");
        setSso(true);
        setAuth("ok");
      })
      .catch((e: any) => {
        if (!alive) return;
        const msg = String(e?.message || e);
        setAuthError(msg);
        setSso(false);
        // 只有明确的鉴权失败才送去登录；5xx / 网络错误说明依赖服务异常，不能误报成未登录。
        setAuth(/^(401|403)\b/.test(msg) ? "anon" : "error");
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    const t = setInterval(() => {
      if (isSso() && document.visibilityState === "visible") setTick((n) => n + 1);
    }, 15000);
    return () => clearInterval(t);
  }, []);

  const go = (key: string) => {
    setPage(key);
    try {
      localStorage.setItem(PAGE_STORAGE, key);
    } catch {
      /* ignore */
    }
  };

  // ⌘B / Ctrl+B 收起/展开模块栏（与 ALKAID 一致）
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "b") {
        e.preventDefault();
        updateRailCollapsed((c) => !c);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const { module, route } = useMemo(() => {
    for (const m of MODULES) {
      const r = m.items.find((i) => i.key === page);
      if (r) return { module: m, route: r };
    }
    const m = MODULES[0];
    return { module: m, route: m.items[0] };
  }, [page]);

  // 浏览器标签页标题跟随当前页面
  useEffect(() => {
    document.title = `${route.label} · Sandbox-PTS`;
  }, [route.label]);

  return (
    <AntApp>
      <Backdrop />
      <div className="ak-shell">
        {embedded ? null : (
        <header className="ak-topnav">
          <a className="ak-brand" href={homePath()} onClick={(e) => { e.preventDefault(); go("overview"); }} aria-label="Sandbox-PTS 首页">
            <BrandMark size={28} />
            <span className="ak-brand-name">Sandbox-PTS</span>
          </a>
          <span className="ak-vr" aria-hidden="true" />
          <nav className="ak-modnav" aria-label="全局导航">
            {MODULES.map((m) => (
              <button
                key={m.id}
                type="button"
                className={m.id === module.id ? "ak-mod on" : "ak-mod"}
                onClick={() => go(m.items[0].key)}
              >
                {m.icon}
                {m.label}
              </button>
            ))}
          </nav>
          <div className="ak-topnav-right">
            {auth === "ok" ? (
              <span
                className="ak-pill ak-pill--ok"
                title="登录态即 ALKAID 登录（cookie alkaid_token），经 ALKAID 反代或网关直连均有效"
              >
                <CheckCircleFilled />
                ALKAID 已登录
              </span>
            ) : null}
            <Btn size="sm" variant="ghost" onClick={refreshNow} title="刷新数据" aria-label="刷新数据">
              <ReloadOutlined spin={spinning} />
            </Btn>
          </div>
        </header>
        )}

        <div className="ak-body">
          <aside className={collapsed ? "ak-rail collapsed" : "ak-rail"} aria-label={`${module.label}导航`}>
            <div className="ak-rail-head">
              {embedded ? <BrandMark size={22} /> : module.icon}
              {!collapsed ? <span className="ak-rail-title">{embedded ? "Sandbox-PTS" : module.label}</span> : null}
              {!collapsed ? (
                <Btn
                  size="xs"
                  variant="ghost"
                  className="ak-btn ak-btn--ghost ak-btn--xs"
                  title="收起侧栏（Ctrl+B）"
                  onClick={() => updateRailCollapsed(true)}
                >
                  <MenuFoldOutlined />
                </Btn>
              ) : null}
            </div>
            <nav className="ak-rail-nav">
              {embedded
                ? MODULES.map((m) => (
                    <div key={m.id} className="ak-rail-group">
                      {!collapsed ? (
                        <div className="ak-rail-group-title">
                          {m.icon}
                          <span>{m.label}</span>
                        </div>
                      ) : null}
                      {m.items.map((it) => (
                        <button
                          key={it.key}
                          type="button"
                          title={it.label}
                          className={it.key === route.key ? "ak-nav-item on" : "ak-nav-item"}
                          onClick={() => go(it.key)}
                        >
                          {it.icon}
                          <span className="ak-nav-text">{it.label}</span>
                        </button>
                      ))}
                    </div>
                  ))
                : module.items.map((it) => (
                    <button
                      key={it.key}
                      type="button"
                      title={it.label}
                      className={it.key === route.key ? "ak-nav-item on" : "ak-nav-item"}
                      onClick={() => go(it.key)}
                    >
                      {it.icon}
                      <span className="ak-nav-text">{it.label}</span>
                    </button>
                  ))}
            </nav>
            <div className="ak-rail-foot">
              {!collapsed ? (
          <div className="ak-rail-live" title="页面会自动刷新数据；对话调试随消息实时更新">
                  <span className="ak-dot ak-dot--live" />
            <span>自动刷新</span>
                </div>
              ) : null}
              <button
                type="button"
                className="ak-rail-btn"
                title={collapsed ? "展开侧栏（Ctrl+B）" : "收起侧栏（Ctrl+B）"}
                aria-label={collapsed ? "展开侧栏" : "收起侧栏"}
                aria-expanded={!collapsed}
                onClick={() => updateRailCollapsed((c) => !c)}
              >
                {collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
                <span style={{ flex: 1, textAlign: "left" }}>{collapsed ? "" : "收起侧栏"}</span>
                {!collapsed ? <span className="ak-kbd">Ctrl B</span> : null}
              </button>
            </div>
          </aside>

          <div className="ak-panel">
            <main className={route.fill ? "ak-main ak-main--fill" : "ak-main"} id="main-content">
              {auth !== "ok" ? (
                auth === "probing" ? (
                  <>
                    <PageHeader title="正在校验登录状态" description="检查 ALKAID 登录态" />
                    <Card pad>
                      <p style={{ margin: 0, fontSize: 13 }} className="ak-muted">
                        正在请求 <code>/api/admin/overview</code> …
                      </p>
                    </Card>
                  </>
                ) : auth === "error" ? (
                  <>
                    <PageHeader title="无法校验登录状态" description="网关或依赖服务暂时不可用" />
                    <Card pad>
                      <p style={{ margin: "0 0 8px", fontSize: 13 }}>
                        请求 <code>/api/admin/overview</code> 失败：
                        <code style={{ marginLeft: 6 }}>{authError || "未知错误"}</code>
                      </p>
                      <p style={{ margin: "0 0 12px", fontSize: 13 }} className="ak-muted">
                        这不是登录失效，重试或检查 Sandbox-PTS 网关 / sandbox-service 是否正常。
                      </p>
                      <Btn size="sm" variant="primary" onClick={() => window.location.reload()}>
                        重试
                      </Btn>
                    </Card>
                  </>
                ) : (
                  <>
                    <PageHeader title="请先登录 ALKAID" description="Sandbox-PTS 沿用 ALKAID 登录鉴权，不单独设立账号或密钥" />
                    <Card pad>
                      <p style={{ margin: "0 0 12px", fontSize: 13 }}>
                        在同一个浏览器里登录 ALKAID 后刷新本页即可进入；从 ALKAID 菜单「引擎与能力 → 沙箱平台」打开也是同一登录态。
                      </p>
                      <Btn
                        size="sm"
                        variant="primary"
                        onClick={() =>
                          window.open(
                            window.location.port === "18080"
                              ? `${window.location.protocol}//${window.location.hostname}:9787/login`
                              : "/login",
                            "_blank",
                            "noopener",
                          )
                        }
                      >
                        前往 ALKAID 登录
                      </Btn>
                    </Card>
                  </>
                )
              ) : (
                <div key={route.key} className={route.fill ? "ak-page ak-page--fill" : "ak-page"}>
                  {route.render(tick, go)}
                </div>
              )}
            </main>
          </div>
        </div>
      </div>
    </AntApp>
  );
}
