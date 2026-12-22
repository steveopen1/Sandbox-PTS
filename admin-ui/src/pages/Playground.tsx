import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { App as AntApp, Checkbox, Dropdown, Image, Modal, Popconfirm, Popover, Select, Tooltip } from "antd";
import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  CheckOutlined,
  ChevronDownOutlined,
  ClockCircleOutlined,
  CloseCircleOutlined,
  CloseOutlined,
  CodeOutlined,
  CopyOutlined,
  DeleteOutlined,
  DesktopOutlined,
  DownloadOutlined,
  EditOutlined,
  FileTextOutlined,
  FolderOutlined,
  FormOutlined,
  GlobalOutlined,
  FullscreenExitOutlined,
  FullscreenOutlined,
  LoadingOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  MessageOutlined,
  MinusSquareOutlined,
  PlusOutlined,
  PlusSquareOutlined,
  PushpinFilled,
  PushpinOutlined,
  ReloadOutlined,
  RightOutlined,
  RobotOutlined,
  SearchOutlined,
  SettingOutlined,
  StopOutlined,
  ThunderboltOutlined,
  UnlockOutlined,
  UserOutlined,
  WarningOutlined,
} from "../icons";
import { api, basePath, evidenceUrl } from "../api";
import type { LLMProfileOption, Overview, PlaygroundMessage, PlaygroundSession, PlaygroundSessionLite, Step, TemplatesResp } from "../types";
import { Btn } from "../ui";
import { Markdown } from "../md";
import { actSummary } from "../labels";

const SID_KEY = "artex_pg_selected";
const DESKTOP_KEY = "artex_pg_desktop";
const RAIL_KEY = "artex_pg_rail_collapsed";
const SETUP_KEY = "artex_pg_setup_open";

/* ── 工具函数 ─────────────────────────────────────────────────────────────── */

function relTime(epochSec?: number | null): string {
  if (!epochSec) return "";
  const diff = Date.now() / 1000 - epochSec;
  if (diff < 60) return "刚刚";
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  const d = new Date(epochSec * 1000);
  return `${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function clockOf(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
}

/** 跨天会话的消息时间戳：当天只显示 HH:mm:ss，更早的消息带 MM-DD。 */
function stampOf(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const now = new Date();
  const sameDay = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
  if (sameDay) return clockOf(iso);
  return `${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

function fmtElapsed(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const r = s % 60;
  if (m >= 60) return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
}

function fmtDuration(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  if (s < 60) return `${s} 秒`;
  return `${Math.floor(s / 60)} 分 ${String(s % 60).padStart(2, "0")} 秒`;
}

/* 沙箱剩余时间：≥1 天按「N 天 H 小时」，≥1 小时按「H 小时 M 分」，否则 mm:ss */
function fmtLeft(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  if (s >= 86400) return `${Math.floor(s / 86400)} 天 ${Math.floor((s % 86400) / 3600)} 小时`;
  if (s >= 3600) return `${Math.floor(s / 3600)} 小时 ${Math.floor((s % 3600) / 60)} 分`;
  return fmtElapsed(s);
}

function fmtWhen(ts: number): string {
  const d = new Date(ts * 1000);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

/* 观看令牌格式：<base64url(JSON payload)>.<hex 签名>，payload = {rid, mode, exp}；解出 exp（毫秒），失败返回 0 */
function tokenExpMs(token: string): number {
  try {
    const seg = token.split(".")[0];
    if (!seg) return 0;
    const b64 = seg.replace(/-/g, "+").replace(/_/g, "/");
    const pad = b64 + "=".repeat((4 - (b64.length % 4)) % 4);
    const payload = JSON.parse(decodeURIComponent(escape(window.atob(pad))));
    return Number(payload?.exp || 0) * 1000;
  } catch {
    return 0;
  }
}

function viewTokenExp(url: string): number {
  const m = url.match(/\/view\/([^/?#]+)/);
  return m ? tokenExpMs(m[1]) : 0;
}

interface ActInfo {
  /** 中文动词（点击/按键/输入/等待/截图…） */
  name: string;
  /** 参数部分，不含动词 */
  text: string;
}

function actInfo(a: unknown): ActInfo {
  const s = actSummary(a);
  return { name: s.verb, text: s.text };
}

function stepSummary(step: Step): { name: string; text: string; kind: "act" | "thought" } {
  const acts = (step.actions || []).map(actInfo);
  if (acts.length === 1) {
    return { name: acts[0].name, text: acts[0].text.slice(0, 180), kind: "act" };
  }
  if (acts.length > 1) {
    const joined = acts.map((a) => (a.text ? `${a.name} ${a.text}` : a.name)).join(" → ");
    return {
      name: `${acts[0].name} +${acts.length - 1}`,
      text: joined.slice(0, 180),
      kind: "act",
    };
  }
  const t = (step.thought || step.caption || "").trim().replace(/\s+/g, " ");
  return { name: "思考", text: t.slice(0, 180), kind: "thought" };
}

function displayTitle(s: { title?: string; template?: string; first_message?: string; session_id?: string }, full?: PlaygroundSession | null): string {
  if (s.title && s.title.trim()) return s.title.trim();
  const firstMsg = full?.messages?.find((m) => m.role === "user" && m.text)?.text;
  const text = (firstMsg || s.first_message || "").trim().replace(/\s+/g, " ");
  if (text) return text.length > 34 ? `${text.slice(0, 34)}…` : text;
  return `调试会话 · ${s.session_id || full?.session_id || ""}`;
}

/** 分组名规范化（与服务端 _pg_group_name 一致）：压缩空白、斜杠转中点、最长 32 字。 */
function sanitizeGroup(v: string): string {
  return (v || "").trim().replace(/\s+/g, " ").replace(/[/\\]/g, "·").slice(0, 32);
}

/* ── 子组件 ───────────────────────────────────────────────────────────────── */

function StepRow({
  runId,
  step,
  live,
  defaultOpen,
}: {
  runId: string;
  step: Step;
  live?: boolean;
  defaultOpen?: boolean;
}) {
  const [override, setOverride] = useState<boolean | null>(null);
  const open = override ?? Boolean(defaultOpen);
  const prevDefault = useRef(Boolean(defaultOpen));
  useEffect(() => {
    // 默认展开状态被外部切换（展开全部 / 最新流式步骤）时，清掉手动覆盖，跟随新的默认值
    if (prevDefault.current !== Boolean(defaultOpen)) {
      prevDefault.current = Boolean(defaultOpen);
      setOverride(null);
    }
  }, [defaultOpen]);
  const sum = stepSummary(step);
  const shot = step.screenshot?.file;
  const acts = step.actions || [];
  const results = step.results;
  const hasResults = Array.isArray(results) ? results.length > 0 : results !== undefined && results !== null;
  return (
    <div className="akc-step">
      <button type="button" className="akc-step-head" onClick={() => setOverride(!open)}>
        <span className={open ? "akc-caret open" : "akc-caret"}>
          <RightOutlined />
        </span>
        {sum.kind === "thought" ? (
          <MessageOutlined className="akc-step-ico thought" />
        ) : (
          <DesktopOutlined className="akc-step-ico" />
        )}
        <span className="akc-step-name">{sum.name}</span>
        {sum.text ? <span className="akc-step-cmd">{sum.text}</span> : null}
        {shot ? (
          <img className="akc-step-thumb" src={evidenceUrl(runId, shot)} alt={`step ${step.seq}`} loading="lazy" />
        ) : null}
        <span className={live ? "akc-step-status run" : "akc-step-status"}>{live ? `#${step.seq} 执行中` : `#${step.seq}`}</span>
      </button>
      {open ? (
        <div className={live ? "akc-step-body live" : "akc-step-body"}>
          {step.thought ? (
            <div>
              <div className="akc-step-label">思考</div>
              <div className="akc-thought">{step.thought}</div>
            </div>
          ) : null}
          {acts.length ? (
            <div>
              <div className="akc-step-label">动作</div>
              <pre className="akc-pre">{JSON.stringify(acts, null, 2)}</pre>
            </div>
          ) : null}
          {hasResults ? (
            <div>
              <div className="akc-step-label">结果</div>
              <pre className="akc-pre">{JSON.stringify(results, null, 2)}</pre>
            </div>
          ) : null}
          {shot ? (
            <Image
              src={evidenceUrl(runId, shot)}
              alt={`step ${step.seq} 截图`}
              className="akc-shot"
              rootClassName="akc-shot-root"
            />
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

/* ── 回合步骤：默认折叠成摘要，支持过滤与连续重复动作合并 ─────────────── */

type StepFilter = "all" | "key" | "input" | "shot";

const STEP_FILTERS: { key: StepFilter; label: string }[] = [
  { key: "all", label: "全部" },
  { key: "key", label: "关键动作" },
  { key: "input", label: "按键与输入" },
  { key: "shot", label: "有截图" },
];

const KEY_VERBS = new Set(["点击", "右键点击", "双击", "三击", "中键点击", "拖动", "滚动", "输入", "按键", "组合键", "移动鼠标"]);

function stepPass(s: Step, f: StepFilter): boolean {
  if (f === "all") return true;
  if (f === "shot") return Boolean(s.screenshot?.file);
  const acts = (s.actions || []).map(actInfo);
  if (f === "input") return acts.some((a) => a.name === "按键" || a.name === "输入" || a.name === "组合键");
  if (f === "key") return acts.some((a) => KEY_VERBS.has(a.name)) || (acts.length === 0 && Boolean(s.thought));
  return true;
}

function groupSteps(steps: Step[]): { key: string; sig: string; items: Step[] }[] {
  const out: { key: string; sig: string; items: Step[] }[] = [];
  for (const s of steps) {
    const sum = stepSummary(s);
    const sig = sum.kind === "thought" ? "" : `${sum.name}|${sum.text}`;
    const last = out[out.length - 1];
    if (sig && last && last.sig === sig) last.items.push(s);
    else out.push({ key: `g${s.seq}`, sig, items: [s] });
  }
  return out;
}

function MergedSteps({ runId, items, defaultOpen }: { runId: string; items: Step[]; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(false);
  const sum = stepSummary(items[0]);
  const shot = items[items.length - 1].screenshot?.file;
  const first = items[0].seq;
  const last = items[items.length - 1].seq;
  return (
    <div className="akc-step akc-step--merged">
      <button type="button" className="akc-step-head" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <span className={open ? "akc-caret open" : "akc-caret"}>
          <RightOutlined />
        </span>
        <DesktopOutlined className="akc-step-ico" />
        <span className="akc-step-name">{sum.name}</span>
        {sum.text ? <span className="akc-step-cmd">{sum.text}</span> : null}
        <span className="akc-step-mul">× {items.length}</span>
        {shot ? <img className="akc-step-thumb" src={evidenceUrl(runId, shot)} alt={`steps ${first}-${last}`} loading="lazy" /> : null}
        <span className="akc-step-status">
          #{first}–{last}
        </span>
      </button>
      {open ? (
        <div className="akc-step-body">
          {items.map((s) => (
            <StepRow key={s.seq} runId={runId} step={s} defaultOpen={defaultOpen} />
          ))}
        </div>
      ) : null}
    </div>
  );
}

function TurnSteps({
  runId,
  steps,
  meta,
  expandAll,
  filter,
}: {
  runId: string;
  steps: Step[];
  meta: string;
  expandAll: boolean;
  filter: StepFilter;
}) {
  const [override, setOverride] = useState<boolean | null>(null);
  const prevExpand = useRef(expandAll);
  useEffect(() => {
    if (prevExpand.current !== expandAll) {
      prevExpand.current = expandAll;
      setOverride(null);
    }
  }, [expandAll]);
  const open = override ?? (expandAll || steps.length <= 6);
  const visible = useMemo(() => steps.filter((s) => stepPass(s, filter)), [steps, filter]);
  const groups = useMemo(() => groupSteps(visible), [visible]);
  const shots = useMemo(() => steps.filter((s) => s.screenshot?.file).length, [steps]);
  const hidden = steps.length - visible.length;
  return (
    <div className="akc-turn">
      <div className="akc-turn-head">
        <button type="button" className="akc-turn-toggle" aria-expanded={open} onClick={() => setOverride(!open)}>
          <span className={open ? "ak-caret open" : "ak-caret"}>
            <RightOutlined />
          </span>
          <span>
            {meta}
            {shots ? ` · ${shots} 张截图` : ""}
          </span>
        </button>
        <span className="akc-turn-hint">{open ? "收起步骤" : hidden ? `过滤掉 ${hidden} 步` : "展开步骤"}</span>
      </div>
      {open ? (
        visible.length ? (
          <div className="akc-steps">
            {groups.map((g) =>
              g.items.length > 1 ? (
                <MergedSteps key={g.key} runId={runId} items={g.items} defaultOpen={expandAll} />
              ) : (
                <StepRow key={g.items[0].seq} runId={runId} step={g.items[0]} defaultOpen={expandAll} />
              ),
            )}
          </div>
        ) : (
          <div className="akc-steps">
            <div className="akc-turn-empty">当前过滤条件下本回合没有匹配的步骤</div>
          </div>
        )
      ) : null}
    </div>
  );
}

function AnswerBlock({ m }: { m: PlaygroundMessage }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const t = window.setTimeout(() => setCopied(false), 1600);
    return () => window.clearTimeout(t);
  }, [copied]);
  const copy = async () => {
    const t = m.text || "";
    if (!t) return;
    try {
      await navigator.clipboard.writeText(t);
      setCopied(true);
    } catch {
      // 非安全上下文 / 无剪贴板权限时的兜底
      const ta = document.createElement("textarea");
      ta.value = t;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy");
        setCopied(true);
      } catch {
        /* ignore */
      }
      ta.remove();
    }
  };
  const cancelled = Boolean(m.cancelled);
  const failed = m.outcome === "error";
  const cls = cancelled ? "akc-answer-body cancel" : failed ? "akc-answer-body err" : "akc-answer-body";
  return (
    <div className="akc-answer">
      <div className="akc-answer-head">
        <span className="akc-answer-avatar" aria-hidden="true">
          <RobotOutlined />
        </span>
        <span className="akc-answer-speaker">Sandbox 助手</span>
        {cancelled ? <span className="akc-answer-state cancel">已停止</span> : null}
        {failed ? <span className="akc-answer-state error">运行失败</span> : null}
      </div>
      <div className={cls}>
        {cancelled || failed ? (
          <span style={{ whiteSpace: "pre-wrap" }}>{m.text || "（已手动停止当前回合）"}</span>
        ) : (
          <Markdown text={m.text || ""} />
        )}
      </div>
      <div className="akc-answer-foot">
        {m.at ? <span className="akc-time">{stampOf(m.at)}</span> : null}
        {m.text ? (
          <button
            type="button"
            className={copied ? "akc-answer-copy done" : "akc-answer-copy"}
            onClick={copy}
            title="复制回答内容"
            aria-label="复制回答内容"
          >
            {copied ? <CheckOutlined /> : <CopyOutlined />} {copied ? "已复制" : "复制"}
          </button>
        ) : null}
      </div>
    </div>
  );
}

/* ALKAID chat's LLMProfileInline: the model choice lives inline in the
   composer context bar, instead of a settings page or a second toolbar. */
function LlmProfileInline({
  profiles,
  selected,
  onChange,
  disabled,
  switching,
}: {
  profiles: LLMProfileOption[];
  selected: string | null;
  onChange: (id: string | null) => void;
  disabled?: boolean;
  switching?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const activeDefault = profiles.find((p) => p.is_default);
  // Explicitly choosing the same profile as the global default is visually
  // identical to “default”: normalize it so the menu never shows two equal rows.
  const effectiveSelected = selected && selected !== activeDefault?.id ? selected : null;
  const current = effectiveSelected ? profiles.find((p) => p.id === effectiveSelected) : null;
  const label = current ? current.name : `默认${activeDefault ? `（${activeDefault.name}）` : ""}`;
  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);

  return (
    <Popover
      open={disabled ? false : open}
      onOpenChange={(next) => { if (!disabled) setOpen(next); }}
      trigger="click"
      placement="topRight"
      arrow={false}
      rootClassName="akc-llm-pop"
      overlayInnerStyle={{ padding: 6 }}
      content={
        <div className="akc-llm-menu" role="listbox" aria-label="选择模型配置">
          <div className="akc-llm-menu-title">选择模型配置</div>
          <button
            type="button"
            role="option"
            aria-selected={effectiveSelected == null}
            className={effectiveSelected == null ? "akc-llm-option on" : "akc-llm-option"}
            onClick={() => { onChange(null); setOpen(false); }}
          >
            <span className="nm">默认{activeDefault ? `（${activeDefault.name}）` : ""}</span>
            {activeDefault ? <span className="meta">{activeDefault.format} · {activeDefault.model}</span> : null}
          </button>
          {profiles
            .filter((p) => p.format !== "jev" && p.id !== activeDefault?.id)
            .map((p) => (
              <button
                key={p.id}
                type="button"
                role="option"
                aria-selected={effectiveSelected === p.id}
                className={effectiveSelected === p.id ? "akc-llm-option on" : "akc-llm-option"}
                onClick={() => { onChange(p.id); setOpen(false); }}
              >
                <span className="nm">{p.name}</span>
                <span className="meta">{p.format} · {p.model}</span>
              </button>
            ))}
        </div>
      }
    >
      <button
        type="button"
        className="akc-llm-trigger"
        disabled={disabled || switching}
        title={`选择模型配置：${label}`}
        aria-label={`选择模型配置，当前：${label}`}
        aria-haspopup="listbox"
        aria-expanded={!disabled && open}
      >
        <ThunderboltOutlined />
        <span className="akc-llm-current">{switching ? "切换中…" : label}</span>
        {switching ? <LoadingOutlined spin /> : <ChevronDownOutlined className="akc-llm-chev" />}
      </button>
    </Popover>
  );
}

/* ── 页面 ─────────────────────────────────────────────────────────────────── */

export default function PlaygroundPage({ tick }: { tick: number }) {
  const { message } = AntApp.useApp();
  const [templates, setTemplates] = useState<TemplatesResp | null>(null);
  const [template, setTemplate] = useState("");
  const [list, setList] = useState<PlaygroundSessionLite[]>([]);
  const [listErr, setListErr] = useState("");
  const [sid, setSid] = useState<string | null>(() => {
    try {
      return sessionStorage.getItem(SID_KEY);
    } catch {
      return null;
    }
  });
  const [session, setSession] = useState<PlaygroundSession | null>(null);
  const [loadErr, setLoadErr] = useState("");
  const [viewUrl, setViewUrl] = useState("");
  const [viewReady, setViewReady] = useState(false);
  const desktopIframeRef = useRef<HTMLIFrameElement | null>(null);
  const [showDesktop, setShowDesktop] = useState<boolean>(() => {
    try {
      const v = localStorage.getItem(DESKTOP_KEY);
      if (v !== null) return v !== "0";
    } catch {
      /* ignore */
    }
    // 窄屏默认收起实时桌面，先看对话；宽屏默认显示
    return typeof window === "undefined" ? true : window.innerWidth >= 1440;
  });
  // 会话列表可收起（窄屏默认收起）；已回收会话默认不显示桌面区，用户主动展开时看最后一张截图
  const [railCollapsed, setRailCollapsed] = useState<boolean>(() => {
    try {
      const v = localStorage.getItem(RAIL_KEY);
      if (v !== null) return v === "1";
    } catch {
      /* ignore */
    }
    return typeof window === "undefined" ? false : window.innerWidth < 1440;
  });
  // Progressive disclosure: template/group/network options are for the NEXT new
  // session only. Keep the primary "new chat" action visible and put the large
  // setup form behind a summary toggle so the session list gets the vertical room.
  const [setupOpen, setSetupOpen] = useState<boolean>(() => {
    try {
      return localStorage.getItem(SETUP_KEY) === "1";
    } catch {
      return false;
    }
  });
  const [closedDeskOpen, setClosedDeskOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [query, setQuery] = useState("");
  const [selectionMode, setSelectionMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [bulkDeleting, setBulkDeleting] = useState(false);
  const [bulkDeleteOpen, setBulkDeleteOpen] = useState(false);
  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameText, setRenameText] = useState("");
  const [collapsedGroups, setCollapsedGroups] = useState<Set<string>>(new Set());
  const [expandAll, setExpandAll] = useState(false);
  const [stepFilter, setStepFilter] = useState<StepFilter>("all");
  const [desktopMax, setDesktopMax] = useState(false);
  const [showJump, setShowJump] = useState(false);
  const [nowSec, setNowSec] = useState(() => Date.now() / 1000);
  const [renewing, setRenewing] = useState(false);
  const [reviving, setReviving] = useState(false);
  // 并发上限与 Agent 模型（来自 /api/admin/overview）：用于新建按钮的上限提示与底部模型标注
  const [limits, setLimits] = useState<{ active: number; max: number; agent: string } | null>(null);
  const [llmProfiles, setLlmProfiles] = useState<LLMProfileOption[]>([]);
  const [switchingProfile, setSwitchingProfile] = useState(false);
  // 分组：新建会话时选定（含「＋ 新建分组…」），列表按分组归类；分组只存在于会话记录上
  const [group, setGroup] = useState("");
  const [newGroupOpen, setNewGroupOpen] = useState(false);
  const [newGroupName, setNewGroupName] = useState("");
  const [renamingGroup, setRenamingGroup] = useState<string | null>(null);
  const [groupRenameText, setGroupRenameText] = useState("");
  const [moveDialog, setMoveDialog] = useState<{ id: string; name: string } | null>(null);
  // 新建会话是否允许访问互联网（接入 egress 网络）；本地记住上次选择
  const [egress, setEgress] = useState<boolean>(() => {
    try {
      return localStorage.getItem("artex_pg_egress") !== "0";
    } catch {
      return true;
    }
  });
  const [egressing, setEgressing] = useState(false);

  const scrollRef = useRef<HTMLDivElement | null>(null);
  const atBottomRef = useRef(true);
  const latestViewRef = useRef("");
  const viewSidRef = useRef<string | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const renameInputRef = useRef<HTMLInputElement | null>(null);
  const newGroupInputRef = useRef<HTMLInputElement | null>(null);
  const groupRenameInputRef = useRef<HTMLInputElement | null>(null);

  const reloadList = useCallback(async () => {
    try {
      const d = await api<PlaygroundSessionLite[]>("/api/admin/playground/sessions");
      setList(d || []);
      setListErr("");
    } catch (e: any) {
      setListErr(String(e?.message || e));
    }
  }, []);

  useEffect(() => {
    // 从「模板 / 镜像」页点「调试」跳转过来时，预选该模板
    let pre = "";
    try {
      pre = sessionStorage.getItem("artex_pg_template") || "";
      if (pre) sessionStorage.removeItem("artex_pg_template");
    } catch {
      /* ignore */
    }
    api<TemplatesResp>("/api/admin/templates")
      .then((d) => {
        setTemplates(d);
        setTemplate((prev) => prev || ((pre && d.templates.some((t) => t.name === pre) ? pre : d.default) || ""));
      })
      .catch(() => undefined);
    api<Overview>("/api/admin/overview")
      .then((o) => {
        setLimits({
          active: Number(o.sandbox?.active || 0),
          max: Number(o.sandbox?.max_active || 0),
          agent: [o.planner?.planner, o.planner?.llm_model].filter(Boolean).join(" · "),
        });
      })
      .catch(() => undefined);
    api<{ profiles: LLMProfileOption[] }>("/api/admin/playground/llm-profiles")
      .then((d) => setLlmProfiles(d.profiles || []))
      .catch(() => undefined);
    reloadList();
  }, [tick, reloadList]);

  // 列表周期刷新（4s）：busy 状态、消息数、步数
  useEffect(() => {
    const h = window.setInterval(() => {
      if (document.visibilityState === "visible") reloadList();
    }, 4000);
    return () => window.clearInterval(h);
  }, [reloadList]);

  // 当前会话轮询：运行中 1s，空闲 3.5s
  useEffect(() => {
    if (!sid) {
      setSession(null);
      setViewUrl("");
      viewSidRef.current = null;
      latestViewRef.current = "";
      return;
    }
    let alive = true;
    let timer: number | undefined;
    const poll = async () => {
      try {
        const d = await api<PlaygroundSession>(`/api/admin/playground/sessions/${encodeURIComponent(sid)}`);
        if (!alive) return;
        setSession(d);
        setLoadErr("");
        latestViewRef.current = d.view_url || "";
        const fresh = d.view_url ? basePath(d.view_url) : "";
        if (viewSidRef.current !== sid) {
          viewSidRef.current = sid;
          setViewUrl(fresh);
        } else if (!fresh) {
          setViewUrl("");
        } else {
          // 观看令牌与沙箱寿命同步：当前令牌已过期或 30 秒内到期时，换成轮询带回的新令牌
          // （服务端按沙箱剩余寿命签发；iframe 随 viewUrl 自动重挂，无需手动刷新页面）
          setViewUrl((cur) => {
            if (!cur) return fresh;
            const exp = viewTokenExp(cur);
            if (exp && exp - Date.now() <= 30000 && viewTokenExp(fresh) > exp) return fresh;
            return cur;
          });
        }
        const busy = Boolean(d.busy) || d.status === "running";
        timer = window.setTimeout(poll, busy ? 1000 : 3500);
      } catch (e: any) {
        if (!alive) return;
        const msg = String(e?.message || e);
        if (msg.startsWith("404")) {
          setSid(null);
          setSession(null);
          setLoadErr("会话不存在或已被删除");
          reloadList();
          return;
        }
        setLoadErr(msg);
        timer = window.setTimeout(poll, 4000);
      }
    };
    poll();
    return () => {
      alive = false;
      if (timer) window.clearTimeout(timer);
    };
  }, [sid, reloadList]);

  // 记忆当前选中的会话（刷新页面后仍停在同一会话）
  useEffect(() => {
    try {
      if (sid) sessionStorage.setItem(SID_KEY, sid);
      else sessionStorage.removeItem(SID_KEY);
    } catch {
      /* ignore */
    }
  }, [sid]);

  // 草稿：按会话存本地，切会话不丢输入
  const draftKey = sid ? `artex_pg_draft_${sid}` : "";
  useEffect(() => {
    if (!draftKey) return;
    try {
      setText(localStorage.getItem(draftKey) || "");
    } catch {
      setText("");
    }
  }, [draftKey]);
  useEffect(() => {
    if (!draftKey) return;
    const t = window.setTimeout(() => {
      try {
        if (text.trim()) localStorage.setItem(draftKey, text);
        else localStorage.removeItem(draftKey);
      } catch {
        /* ignore */
      }
    }, 300);
    return () => window.clearTimeout(t);
  }, [text, draftKey]);

  // 输入框随内容自适应高度
  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(200, Math.max(40, el.scrollHeight))}px`;
  }, [text, sid]);

  const busy = Boolean(session?.busy) || session?.status === "running";
  const closed = session?.status === "closed";
  const messages = session?.messages || [];
  const steps = session?.steps || [];
  // 桌面区：已回收会话默认收起；用户主动展开时用最后一张截图 + 「历史画面」蒙层代替黑屏
  const desktopOn = Boolean(showDesktop && session && (!closed || closedDeskOpen));
  const lastShot = useMemo(() => {
    for (let i = steps.length - 1; i >= 0; i -= 1) {
      const f = steps[i].screenshot?.file;
      if (f) return f;
    }
    return "";
  }, [steps]);
  useEffect(() => {
    setClosedDeskOpen(false);
  }, [sid]);

  const lastSeqTo = useMemo(() => {
    let mx = 0;
    for (const m of messages) {
      if (m.role === "assistant") {
        const to = m.seq_to ?? 0;
        if (to > mx) mx = to;
      }
    }
    return mx;
  }, [messages]);
  const liveSteps = useMemo(
    () => (busy ? steps.filter((s) => s.seq > lastSeqTo) : []),
    [busy, steps, lastSeqTo],
  );

  // 自动滚动：贴底时才跟随新内容
  const lastCountRef = useRef(0);
  useEffect(() => {
    const total = messages.length + steps.length;
    const el = scrollRef.current;
    if (!el) return;
    if (atBottomRef.current || lastCountRef.current === 0) {
      el.scrollTop = el.scrollHeight;
    }
    lastCountRef.current = total;
  }, [messages.length, steps.length, busy, sid]);

  useEffect(() => {
    atBottomRef.current = true;
    setShowJump(false);
    setExpandAll(false);
    setDesktopMax(false);
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [sid]);

  // 运行中的回合计时（1s 刷新）：以本轮最后一条用户消息的 at 为起点；
  // 空闲时也按 10s 滴答一次，用于沙箱到期倒计时（「余 mm:ss」）
  const expAt = session?.expires_at || 0;
  useEffect(() => {
    if (!busy && !(sid && expAt && !closed)) return;
    setNowSec(Date.now() / 1000);
    const h = window.setInterval(() => setNowSec(Date.now() / 1000), busy ? 1000 : 10000);
    return () => window.clearInterval(h);
  }, [busy, sid, expAt, closed]);

  const lastUserAt = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      if (messages[i].role === "user" && messages[i].at) return messages[i].at as string;
    }
    return "";
  }, [messages]);
  const runElapsed = useMemo(() => {
    if (!busy || !lastUserAt) return 0;
    const t = new Date(lastUserAt).getTime();
    if (Number.isNaN(t)) return 0;
    return Math.max(0, nowSec - t / 1000);
  }, [busy, lastUserAt, nowSec]);
  const expLeft = expAt && !closed ? expAt - nowSec : null;

  const scrollToBottom = () => {
    const el = scrollRef.current;
    if (!el) return;
    atBottomRef.current = true;
    setShowJump(false);
    el.scrollTo({ top: el.scrollHeight, behavior: "smooth" });
  };

  // 实时桌面就绪探测：新建/重建的沙箱里 websockify 可能尚未监听，直接挂 iframe 会让
  // noVNC 停在「Failed when connecting」。先用 HTTP 探测 noVNC 静态页
  // （<base>/vnc/<token>/vnc.html，与 WebSocket 走同一上游端口），就绪后才挂 iframe
  // （2.5 s 重试，最多 100 s）。
  useEffect(() => {
    if (!viewUrl || closed) {
      setViewReady(false);
      return;
    }
    let alive = true;
    let timer: number | undefined;
    let tries = 0;
    setViewReady(false);
    const m = viewUrl.match(/\/view\/([^/?#]+)/);
    const probeUrl = m ? basePath(`/vnc/${m[1]}/vnc.html`) : viewUrl;
    const probe = async () => {
      tries += 1;
      try {
        const r = await fetch(probeUrl, { method: "GET", cache: "no-store", credentials: "same-origin" });
        if (!alive) return;
        if (r.ok) {
          setViewReady(true);
          return;
        }
        if ((r.status === 401 || r.status === 403) && sid) {
          // 观看令牌过期/失效：立刻向网关要一张新令牌（按沙箱剩余寿命签发），
          // viewUrl 变化后本 effect 重跑并用新令牌探测，直播画面自动恢复
          try {
            const d = await api<PlaygroundSession>(`/api/admin/playground/sessions/${encodeURIComponent(sid)}`);
            if (!alive) return;
            if (d.view_url) {
              const u = basePath(d.view_url);
              setViewUrl((cur) => (u === cur ? cur : u));
            }
          } catch {
            /* 下一轮 poll 再试 */
          }
        }
      } catch {
        /* retry */
      }
      if (!alive) return;
      if (tries < 40) timer = window.setTimeout(probe, 2500);
    };
    void probe();
    return () => {
      alive = false;
      if (timer) window.clearTimeout(timer);
    };
  }, [viewUrl, closed, sid]);

  const selectSession = (id: string | null) => {
    if (selectionMode) return;
    if (id === sid) return;
    setSid(id);
    setLoadErr("");
    if (!id) setSession(null);
  };

  const createSession = async () => {
    setCreating(true);
    try {
      const d = await api<PlaygroundSession>("/api/admin/playground/sessions", {
        method: "POST",
        json: { template: template || undefined, group: group || undefined, egress },
      });
      setSession(d);
      viewSidRef.current = d.session_id;
      latestViewRef.current = d.view_url || "";
      setViewUrl(d.view_url ? basePath(d.view_url) : "");
      setSid(d.session_id);
      setLoadErr("");
      const leftDays = d.expires_at ? Math.round((d.expires_at - Date.now() / 1000) / 86400) : 0;
      message.success(
        `已创建调试沙箱 ${d.sandbox_id}${group ? `（分组「${group}」）` : ""}${d.egress ? " · 已联网" : " · 仅内网"}` +
          `${leftDays ? ` · 有效期 ${leftDays} 天` : ""}` +
          `${d.reclaimed?.length ? `；并发上限已满，已回收空闲沙箱 ${d.reclaimed.join("、")}（历史保留，可重建续聊）` : ""}`,
      );
      reloadList();
    } catch (e: any) {
      message.error(e.message);
    }
    setCreating(false);
  };

  const sendText = async (raw: string) => {
    const t = raw.trim();
    if (!session || !t || busy || closed || sending) return;
    const fromComposer = raw === text;
    setSending(true);
    if (fromComposer) setText("");
    try {
      await api(`/api/admin/playground/sessions/${encodeURIComponent(session.session_id)}/messages`, {
        method: "POST",
        json: { text: t },
      });
      // 乐观回显：后端同步落库用户消息，下一轮 1s 轮询会补齐步骤与回答
      setSession((prev) =>
        prev ? { ...prev, busy: true, status: "running", messages: [...prev.messages, { role: "user", text: t, at: new Date().toISOString() }] } : prev,
      );
      atBottomRef.current = true;
      reloadList();
    } catch (e: any) {
      message.error(e.message);
      if (fromComposer) setText(t);
    }
    setSending(false);
  };
  const send = () => void sendText(text);

  const stop = async () => {
    if (!session || stopping) return;
    setStopping(true);
    try {
      await api(`/api/admin/playground/sessions/${encodeURIComponent(session.session_id)}/stop`, { method: "POST" });
      message.info("已请求停止当前回合");
    } catch (e: any) {
      message.error(e.message);
    }
    setStopping(false);
  };

  const destroySession = async (id: string) => {
    try {
      await api(`/api/admin/playground/sessions/${encodeURIComponent(id)}`, { method: "DELETE" });
      message.success("调试会话已销毁");
      if (id === sid) {
        setSid(null);
        setSession(null);
        setViewUrl("");
      }
      reloadList();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const patchSession = async (id: string, body: { title?: string; pinned?: boolean }) => {
    try {
      const d = await api<PlaygroundSession>(`/api/admin/playground/sessions/${encodeURIComponent(id)}`, {
        method: "PATCH",
        json: body,
      });
      if (id === sid) setSession((prev) => (prev ? { ...prev, title: d.title, pinned: d.pinned } : prev));
      setList((prev) => prev.map((x) => (x.session_id === id ? { ...x, title: d.title, pinned: d.pinned } : x)));
    } catch (e: any) {
      message.error(e.message);
      reloadList();
    }
  };

  const commitRename = (id: string) => {
    const next = renameText.trim();
    setRenamingId(null);
    const cur = list.find((x) => x.session_id === id);
    const curTitle = cur?.title || "";
    if (next === curTitle) return;
    patchSession(id, { title: next });
  };

  const togglePinned = (x: PlaygroundSessionLite) => {
    patchSession(x.session_id, { pinned: !x.pinned });
  };

  const toggleSelect = (id: string, checked: boolean) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  };

  const exitSelectionMode = () => {
    setSelectionMode(false);
    setSelectedIds(new Set());
  };

  const deleteSelected = async () => {
    const ids = [...selectedIds];
    if (!ids.length) return;
    setBulkDeleting(true);
    const results = await Promise.allSettled(
      ids.map((id) => api(`/api/admin/playground/sessions/${encodeURIComponent(id)}`, { method: "DELETE" })),
    );
    const failed = results.filter((r) => r.status === "rejected").length;
    setBulkDeleting(false);
    setBulkDeleteOpen(false);
    if (ids.includes(sid || "")) {
      setSid(null);
      setSession(null);
      setViewUrl("");
    }
    exitSelectionMode();
    if (failed > 0) message.warning(`已删除 ${ids.length - failed} 个会话，${failed} 个删除失败`);
    else message.success(`已删除 ${ids.length} 个对话`);
    reloadList();
  };

  /* 新页面接管控制（§13.47 / §13.57）：对话框右侧保持只读观看；接管控制在新标签页进行——
     向网关要一张 control 令牌（≤1h，仅登录控制台可签），新页面直接进入原生 noVNC 页面。
     键盘输入、全屏、额外按键与剪贴板均使用 noVNC 自带工具栏；分享链接仍是 view 令牌只读。 */
  const openControlPage = async () => {
    if (!session) return;
    try {
      const d = await api<{ view_url: string; expires_in: number }>(
        `/api/admin/playground/sessions/${encodeURIComponent(session.session_id)}/control-token`,
        { method: "POST" },
      );
      const u = basePath(d.view_url);
      window.open(u, "_blank", "noopener");
      message.success("已在新窗口打开控制桌面：使用 noVNC 自带工具栏操作（全屏、额外按键、剪贴板）；本页保持只读");
    } catch (e: any) {
      message.error(e.message || "打开控制页面失败");
    }
  };

  // 统一右侧桌面底色（§13.48）：noVNC 把画布外围（letterbox）默认涂成 rgb(40,40,40)，
  // 与外壳底色不一致；同源 iframe 注入样式把 html/body/#noVNC_container/screen 统一为 --ak-shell。
  useEffect(() => {
    const iframe = desktopIframeRef.current;
    if (!iframe || closed || !desktopOn || !viewUrl) return;
    const STYLE_ID = "ak-vnc-bg";
    const CSS =
      "html,body,#noVNC_container{background:#0a0f1a !important}#noVNC_container>div{background:#0a0f1a !important}";
    const apply = () => {
      const d = iframe.contentDocument;
      if (!d || !d.head || d.getElementById(STYLE_ID)) return;
      const st = d.createElement("style");
      st.id = STYLE_ID;
      st.textContent = CSS;
      d.head.appendChild(st);
    };
    apply();
    const timer = window.setInterval(apply, 400); // iframe 重挂（令牌刷新）后重新注入
    return () => window.clearInterval(timer);
  }, [viewUrl, viewReady, desktopOn, closed]);

  const refreshView = async () => {
    if (!session) return;
    try {
      const d = await api<PlaygroundSession>(`/api/admin/playground/sessions/${encodeURIComponent(session.session_id)}`);
      setSession(d);
      latestViewRef.current = d.view_url || "";
      if (!d.view_url) {
        setViewUrl("");
        message.info("沙箱已回收，实时画面不可用");
        return;
      }
      // 带一个时间戳参数强制重挂 iframe（同一秒内重签的令牌字符串可能相同，仅靠 key 不会重载）
      setViewReady(false);
      setViewUrl(`${basePath(d.view_url)}?r=${Date.now()}`);
      message.success("画面已刷新");
    } catch (e: any) {
      message.error(e.message);
    }
  };

  /* 沙箱生命周期：续期（重置为默认有效期 7 天）与重建（沙箱回收后沿用同一会话继续对话） */
  const renewSandbox = async () => {
    if (!session || renewing) return;
    setRenewing(true);
    try {
      const d = await api<PlaygroundSession>(`/api/admin/playground/sessions/${encodeURIComponent(session.session_id)}/renew`, {
        method: "POST",
        json: {},
      });
      setSession((prev) =>
        prev ? { ...prev, expires_at: d.expires_at, view_url: d.view_url || prev.view_url } : d,
      );
      if (d.view_url) latestViewRef.current = d.view_url;
      if (d.expires_at) {
        const leftDays = Math.max(1, Math.round((d.expires_at - Date.now() / 1000) / 86400));
        message.success(`沙箱已续期至 ${fmtWhen(d.expires_at)}（有效期 ${leftDays} 天）`);
      } else message.success("沙箱已续期 7 天");
      reloadList();
    } catch (e: any) {
      message.error(e.message);
    }
    setRenewing(false);
  };

  const reviveSandbox = async () => {    if (!session || reviving) return;
    setReviving(true);
    try {
      const d = await api<PlaygroundSession>(`/api/admin/playground/sessions/${encodeURIComponent(session.session_id)}/revive`, {
        method: "POST",
        json: {},
      });
      setSession(d);
      viewSidRef.current = d.session_id;
      latestViewRef.current = d.view_url || "";
      setViewUrl(d.view_url ? basePath(d.view_url) : "");
      setLoadErr("");
      message.success(
        `已重建调试沙箱 ${d.sandbox_id}，可继续对话` +
          `${d.reclaimed?.length ? `（并发上限已满，已回收空闲沙箱 ${d.reclaimed.join("、")}，历史保留）` : ""}`,
      );
      reloadList();
    } catch (e: any) {
      message.error(e.message);
    }
    setReviving(false);
  };

  /* 联网开关：接入/断开 egress 网桥（NAT 出站 + DNS），对运行中的沙箱即时生效 */
  const toggleEgress = async () => {
    if (!session || egressing || closed) return;
    const next = !session.egress;
    setEgressing(true);
    try {
      const d = await api<PlaygroundSession>(`/api/admin/playground/sessions/${encodeURIComponent(session.session_id)}/egress`, {
        method: "POST",
        json: { enabled: next },
      });
      setSession((prev) => (prev ? { ...prev, egress: d.egress } : d));
      message.success(next ? "已开启联网：沙箱接入 egress 网络（NAT 出站 + DNS）" : "已切换为仅内网：沙箱断开 egress 网络");
    } catch (e: any) {
      message.error(e.message);
    }
    setEgressing(false);
  };

  /* 导出对话记录：Markdown（人读 / 留证）与 JSON（原始数据） */
  const downloadBlob = (name: string, content: string, mime: string) => {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1500);
  };

  const buildMarkdown = (): string => {
    if (!session) return "";
    const lines: string[] = [];
    const d = new Date((session.created_at || 0) * 1000);
    lines.push(`# ${activeTitle}`, "");
    lines.push(`- 会话：\`${session.session_id}\` · 模板：${session.template}${session.image ? `（${session.image}）` : ""}`);
    lines.push(`- 创建时间：${d.toLocaleString("zh-CN", { hour12: false })} · 状态：${closed ? "沙箱已回收" : busy ? "运行中" : "就绪"}`);
    lines.push(`- 统计：${turns} 轮对话 · ${steps.length} 步 · ${shots} 张截图`, "");
    let cursor = 0;
    for (const m of messages) {
      if (m.role === "user") {
        lines.push(`## 用户 · ${stampOf(m.at) || "—"}`, "", m.text, "");
        continue;
      }
      const from = m.seq_from ?? cursor + 1;
      const to = m.seq_to ?? (steps.length ? steps[steps.length - 1].seq : cursor);
      const turnSteps = steps.filter((s) => s.seq >= from && s.seq <= to);
      cursor = Math.max(cursor, to);
      const meta = [`${turnSteps.length} 步`];
      if (m.at) meta.push(`完成于 ${stampOf(m.at)}`);
      if (m.cancelled) meta.push("已手动停止");
      if (m.outcome === "error") meta.push("运行失败");
    lines.push(`## Sandbox 助手 · ${meta.join(" · ")}`, "");
      if (turnSteps.length) {
        lines.push("| # | 步骤 | 动作 | 截图 |", "| --- | --- | --- | --- |");
        for (const s of turnSteps) {
          const sum = stepSummary(s);
          const shot = s.screenshot?.file ? `\`${s.screenshot.file}\`` : "";
          lines.push(`| ${s.seq} | ${sum.name} | ${String(sum.text || "").replace(/\|/g, "\\|")} | ${shot} |`);
        }
        lines.push("");
      }
      lines.push(m.text || "（无回答）", "");
    }
    if (busy) lines.push("_（导出时本轮仍在运行，以上为当前快照）_");
    return lines.join("\n");
  };

  const exportSession = (kind: "md" | "json") => {
    if (!session) return;
    const base = `sandbox-pts-${session.session_id}`;
    if (kind === "json") {
      downloadBlob(`${base}.json`, JSON.stringify({ exported_at: new Date().toISOString(), session }, null, 2), "application/json;charset=utf-8");
      message.success("已导出 JSON 数据");
    } else {
      downloadBlob(`${base}.md`, buildMarkdown(), "text/markdown;charset=utf-8");
      message.success("已导出 Markdown 记录");
    }
  };

  const toggleDesktop = () => {
    setShowDesktop((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(DESKTOP_KEY, next ? "1" : "0");
      } catch {
        /* ignore */
      }
      return next;
    });
  };

  const toggleRail = () => {
    setRailCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(RAIL_KEY, next ? "1" : "0");
      } catch {
        /* ignore */
      }
      return next;
    });
  };

  /* 左列筛选 / 分组 */
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return list;
    return list.filter((x) => {
      const hay = [x.title || "", x.first_message || "", x.session_id, x.template || "", x.group || ""].join(" ").toLowerCase();
      return hay.includes(q);
    });
  }, [list, query]);

  const pinnedList = useMemo(() => filtered.filter((x) => x.pinned), [filtered]);
  // 分组列表：从会话记录派生（按最近活动首次出现排序），当前新建选择里的新组名也并入选项
  const groupNames = useMemo(() => {
    const seen = new Set<string>();
    const arr: string[] = [];
    for (const x of list) {
      const g = (x.group || "").trim();
      if (g && !seen.has(g)) {
        seen.add(g);
        arr.push(g);
      }
    }
    return arr;
  }, [list]);
  const groupOptions = useMemo(
    () => Array.from(new Set([...groupNames, ...(group ? [group] : [])])),
    [groupNames, group],
  );
  const groups = useMemo(() => {
    const m = new Map<string, PlaygroundSessionLite[]>();
    for (const x of filtered) {
      if (x.pinned) continue;
      const k = (x.group || "").trim();
      const arr = m.get(k);
      if (arr) arr.push(x);
      else m.set(k, [x]);
    }
    const entries = [...m.entries()];
    entries.sort((a, b) => (a[0] === b[0] ? 0 : !a[0] ? 1 : !b[0] ? -1 : 0)); // 「未分组」排最后，其余按最近活动
    return entries.map(([key, items]) => ({ key, items }));
  }, [filtered]);

  const toggleGroup = (key: string) => {
    setCollapsedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  /* 分组操作：新建（写进新建会话的选择）、重命名、解散、移动会话 */
  const createGroupFromInput = () => {
    const name = sanitizeGroup(newGroupName);
    if (!name) {
      message.warning("请输入分组名称");
      return;
    }
    setGroup(name);
    setNewGroupOpen(false);
    setNewGroupName("");
    message.success(`已选择分组「${name}」，新建的对话将归入该分组`);
  };

  const commitGroupRename = async (from: string) => {
    const to = sanitizeGroup(groupRenameText);
    setRenamingGroup(null);
    if (!from || to === from) return;
    try {
      const d = await api<{ renamed: number }>("/api/admin/playground/groups/rename", {
        method: "POST",
        json: { name: from, to },
      });
      if (group === from) setGroup(to);
      message.success(
        to ? `分组已重命名为「${to}」（${d.renamed} 个会话）` : `已解散分组「${from}」（${d.renamed} 个会话移回未分组）`,
      );
      reloadList();
    } catch (e: any) {
      message.error(e.message);
      reloadList();
    }
  };

  const clearGroup = async (name: string) => {
    if (!name) return;
    try {
      const d = await api<{ cleared: number }>(`/api/admin/playground/groups/${encodeURIComponent(name)}`, {
        method: "DELETE",
      });
      if (group === name) setGroup("");
      message.success(`已解散分组「${name}」（${d.cleared} 个会话移回未分组）`);
      reloadList();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const moveToGroup = async (x: PlaygroundSessionLite, target: string) => {
    if ((x.group || "") === target) return;
    try {
      await api<PlaygroundSession>(`/api/admin/playground/sessions/${encodeURIComponent(x.session_id)}`, {
        method: "PATCH",
        json: { group: target },
      });
      if (x.session_id === sid) setSession((prev) => (prev ? { ...prev, group: target } : prev));
      message.success(target ? `已移入分组「${target}」` : "已移回未分组");
      reloadList();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const confirmMoveNewGroup = async () => {
    if (!moveDialog) return;
    const name = sanitizeGroup(moveDialog.name);
    if (!name) {
      message.warning("请输入分组名称");
      return;
    }
    const target = list.find((x) => x.session_id === moveDialog.id);
    setMoveDialog(null);
    if (target) await moveToGroup(target, name);
    setGroup(name);
  };

  const templateOptions = useMemo(
    () => (templates?.templates || []).map((t) => ({ value: t.name, label: `${t.name} · ${t.image}` })),
    [templates],
  );

  const turns = useMemo(() => messages.filter((m) => m.role === "assistant").length, [messages]);
  const shots = useMemo(() => steps.filter((s) => s.screenshot?.file).length, [steps]);
  const selectedCount = selectedIds.size;
  const allVisibleIds = filtered.map((x) => x.session_id);
  const allVisibleChecked = allVisibleIds.length > 0 && allVisibleIds.every((id) => selectedIds.has(id));

  const activeTitle = session ? displayTitle(session, session) : "";
  const atLimit = Boolean(limits && limits.max > 0 && limits.active >= limits.max);
  const setupVisible = setupOpen || newGroupOpen;
  const templateLabel = template || templates?.default || "default";
  const setupSummary = `${templateLabel} · ${group || "未分组"} · ${egress ? "允许联网" : "仅内网"}`;
  const changeLlmProfile = async (profileId: string | null) => {
    if (!session || switchingProfile || busy) return;
    setSwitchingProfile(true);
    try {
      const d = await api<PlaygroundSession>(
        `/api/admin/playground/sessions/${encodeURIComponent(session.session_id)}/model`,
        { method: "PATCH", json: { llm_profile_id: profileId } },
      );
      setSession((prev) => (prev && prev.session_id === d.session_id ? { ...prev, llm_profile_id: d.llm_profile_id ?? null } : prev));
    } catch (e: any) {
      message.error("切换模型失败：" + (e?.message || e));
    } finally {
      setSwitchingProfile(false);
    }
  };

  const renderItems = () => {
    const items: ReactNode[] = [];
    let cursor = 0;
    let lastUserAtIso = "";
    let prevUserText = "";
    messages.forEach((m, i) => {
      if (m.role === "user") {
        lastUserAtIso = m.at || "";
        prevUserText = m.text || "";
        items.push(
          <div className="akc-user" key={`u${i}`}>
            <div className="akc-user-col">
              <div className="akc-user-bubble">{m.text}</div>
              {m.at ? <span className="akc-time">{stampOf(m.at)}</span> : null}
            </div>
            <span className="akc-avatar">
              <UserOutlined />
            </span>
          </div>,
        );
        return;
      }
      const from = m.seq_from ?? cursor + 1;
      const to = m.seq_to ?? Math.max(cursor, steps.length ? steps[steps.length - 1].seq : cursor);
      const turnSteps = steps.filter((s) => s.seq >= from && s.seq <= to);
      cursor = Math.max(cursor, to);
      // 回合元信息：步数 · 耗时（相邻用户消息 → 本条回答的墙钟差）
      let turnMeta = `${turnSteps.length} 步`;
      if (lastUserAtIso && m.at) {
        const t0 = new Date(lastUserAtIso).getTime();
        const t1 = new Date(m.at).getTime();
        if (!Number.isNaN(t0) && !Number.isNaN(t1) && t1 >= t0) turnMeta += ` · 耗时 ${fmtDuration((t1 - t0) / 1000)}`;
      }
      if (m.cancelled) turnMeta += " · 已手动停止";
      if (m.outcome === "error") turnMeta += " · 运行失败";
      items.push(
        <div key={`a${i}`}>
          {turnSteps.length ? (
            <TurnSteps runId={session!.run_id} steps={turnSteps} meta={turnMeta} expandAll={expandAll} filter={stepFilter} />
          ) : (
            <div className="akc-turnmeta">
              <CheckOutlined /> {turnMeta}
            </div>
          )}
          <AnswerBlock m={m} />
          {m.outcome === "error" && !busy && !closed && prevUserText ? (
            <div className="akc-retry-row">
              <Btn
                size="xs"
                variant="outline"
                disabled={sending}
                onClick={() => sendText(prevUserText)}
                title="重新发送上一条指令（新开一个回合）"
              >
                <ReloadOutlined /> 重试这条指令
              </Btn>
            </div>
          ) : null}
        </div>,
      );
    });
    if (busy) {
      const live = steps.filter((s) => s.seq > cursor);
      items.push(
        <div key="live">
          {live.length ? (
            <div className="akc-steps">
              {live.map((s, idx) => (
                <StepRow
                  key={s.seq}
                  runId={session!.run_id}
                  step={s}
                  live
                  defaultOpen={expandAll || idx === live.length - 1}
                />
              ))}
            </div>
          ) : null}
          <div className="akc-streaming">
            <span className="akc-dots">
              <i />
              <i />
              <i />
            </span>
            {live.length ? `实时流式中… ${fmtElapsed(runElapsed)} · 已 ${live.length} 步` : `Sandbox 助手正在处理当前任务… ${fmtElapsed(runElapsed)}`}
          </div>
        </div>,
      );
    }
    return items;
  };

  const renderItem = (x: PlaygroundSessionLite) => {
    const pinned = Boolean(x.pinned);
    const running = x.busy || x.status === "running";
    const closedItem = x.status === "closed";
    const title = displayTitle(x);
    const onItemActivate = () => {
      if (selectionMode) {
        toggleSelect(x.session_id, !selectedIds.has(x.session_id));
        return;
      }
      selectSession(x.session_id);
    };
    return (
      <div
        key={x.session_id}
        className={x.session_id === sid ? "akc-item on" : "akc-item"}
        onClick={onItemActivate}
        role="button"
        tabIndex={0}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") onItemActivate();
        }}
      >
        {selectionMode ? (
          <Checkbox
            checked={selectedIds.has(x.session_id)}
            onClick={(e) => e.stopPropagation()}
            onChange={(e) => toggleSelect(x.session_id, e.target.checked)}
          />
        ) : null}
        <div className="akc-item-main">
          {renamingId === x.session_id ? (
            <input
              ref={renameInputRef}
              className="ak-input"
              style={{ height: 26, fontSize: 12.5, padding: "0 6px", width: "100%" }}
              value={renameText}
              autoFocus
              onClick={(e) => e.stopPropagation()}
              onChange={(e) => setRenameText(e.target.value)}
              onBlur={() => commitRename(x.session_id)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  commitRename(x.session_id);
                } else if (e.key === "Escape") {
                  setRenamingId(null);
                }
              }}
            />
          ) : (
            <div className="akc-item-title">
              {pinned ? <PushpinFilled className="pin" /> : null}
              <span className="txt" title={title}>
                {title}
              </span>
            </div>
          )}
          <div className="akc-item-sub">
            <span className={running ? "akc-dot busy" : closedItem ? "akc-dot closed" : "akc-dot"} />
            <span>
              {running ? "工作中" : closedItem ? "沙箱已回收" : "就绪"} · {x.messages} 条消息 · {x.steps} 步 · {x.template}
            </span>
          </div>
        </div>
        {!selectionMode ? (
          <>
            <span className="akc-time">{relTime(x.last_at || x.created_at)}</span>
            <span className="akc-item-actions" onClick={(e) => e.stopPropagation()}>
              <Dropdown
                trigger={["click"]}
                menu={{
                  items: [
                    { key: "__none__", label: "未分组" },
                    ...(groupNames.length
                      ? [{ type: "divider" as const }, ...groupNames.map((g) => ({ key: g, label: g }))]
                      : []),
                    { type: "divider" as const },
                    { key: "__new__", icon: <PlusOutlined />, label: "新建分组并移入…" },
                  ],
                  selectable: true,
                  selectedKeys: [x.group || "__none__"],
                  onClick: ({ key }) => {
                    if (key === "__new__") setMoveDialog({ id: x.session_id, name: "" });
                    else void moveToGroup(x, key === "__none__" ? "" : key);
                  },
                }}
              >
                <button type="button" className="akc-iconbtn" title="移动到分组" aria-label="移动到分组">
                  <FolderOutlined />
                </button>
              </Dropdown>
              <Tooltip title={pinned ? "取消置顶" : "置顶"}>
                <button type="button" className="akc-iconbtn" onClick={() => togglePinned(x)} aria-label={pinned ? "取消置顶" : "置顶"}>
                  {pinned ? <PushpinFilled /> : <PushpinOutlined />}
                </button>
              </Tooltip>
              <Tooltip title="重命名">
                <button
                  type="button"
                  className="akc-iconbtn"
                  aria-label="重命名"
                  onClick={() => {
                    setRenamingId(x.session_id);
                    setRenameText(x.title || displayTitle(x));
                  }}
                >
                  <EditOutlined />
                </button>
              </Tooltip>
              <Popconfirm
                title="删除该调试会话与其沙箱？"
                description="对话记录与实时沙箱会一并销毁"
                okText="删除"
                cancelText="取消"
                okButtonProps={{ danger: true }}
                onConfirm={() => destroySession(x.session_id)}
              >
                <button type="button" className="akc-iconbtn danger" title="删除" aria-label="删除会话">
                  <DeleteOutlined />
                </button>
              </Popconfirm>
            </span>
          </>
        ) : null}
      </div>
    );
  };

  return (
    <div className="akc-page">
      <div className={railCollapsed ? "akc-grid rail-min" : "akc-grid"}>
        {/* ── 左列：会话列表（ALKAID /chat 左栏） ─────────────────────────── */}
        <aside className={railCollapsed ? "akc-rail min" : "akc-rail"} aria-label="调试会话列表">
          {railCollapsed ? (
            <button type="button" className="akc-iconbtn" title="展开会话列表" aria-label="展开会话列表" onClick={toggleRail}>
              <MenuUnfoldOutlined />
            </button>
          ) : (
            <>
          <div className="akc-rail-head">
            <div className="akc-rail-top">
              <span className="akc-rail-caption">对话调试</span>
              <button type="button" className="akc-iconbtn" title="收起会话列表" aria-label="收起会话列表" onClick={toggleRail}>
                <MenuFoldOutlined />
              </button>
            </div>
            <Btn
              variant="primary"
              className="akc-newbtn"
              disabled={creating || atLimit}
              onClick={createSession}
              title={atLimit ? `并发上限已满（${limits?.active}/${limits?.max}）：先结束或删除其他沙箱再新建` : undefined}
            >
              {creating ? <LoadingOutlined /> : <PlusOutlined />} 新建对话
            </Btn>
            {limits && limits.max > 0 ? (
              <div
                className={atLimit ? "akc-limit full" : "akc-limit"}
                title={`沙箱服务并发上限 ${limits.max}（含手动沙箱与复现运行）`}
              >
                <span className="lbl">活跃沙箱</span>
                <span className="val">
                  {limits.active} / {limits.max}
                </span>
              </div>
            ) : null}
            <button
              type="button"
              className="akc-setup-toggle"
              aria-expanded={setupVisible}
              aria-controls="akc-new-setup"
              onClick={() => {
                const next = !setupVisible;
                setSetupOpen(next);
                if (!next) {
                  setNewGroupOpen(false);
                  setNewGroupName("");
                }
                try {
                  localStorage.setItem(SETUP_KEY, next ? "1" : "0");
                } catch {
                  /* ignore */
                }
              }}
            >
              <SettingOutlined className="lead" />
              <span className="t">新会话设置</span>
              <span className="s" title={setupSummary}>
                {setupSummary}
              </span>
              <RightOutlined className={setupVisible ? "chev open" : "chev"} />
            </button>
            {setupVisible ? (
              <div id="akc-new-setup" className="akc-setup-body">
                <div className="akc-tplrow">
                  <span className="lbl">模板</span>
                  <Select
                    size="small"
                    value={template || undefined}
                    onChange={setTemplate}
                    options={templateOptions}
                    placeholder="默认模板"
                    style={{ width: "100%" }}
                  />
                </div>
                <div className="akc-tplrow">
                  <span className="lbl">分组</span>
                  <select
                    className="ak-select akc-groupsel"
                    aria-label="新建对话所属分组"
                    value={newGroupOpen ? "__new__" : group}
                    onChange={(e) => {
                      const v = e.target.value;
                      if (v === "__new__") {
                        setNewGroupOpen(true);
                        setNewGroupName("");
                        window.setTimeout(() => newGroupInputRef.current?.focus(), 30);
                        return;
                      }
                      setNewGroupOpen(false);
                      setGroup(v);
                    }}
                  >
                    <option value="">未分组</option>
                    {groupOptions.map((g) => (
                      <option key={g} value={g}>
                        {g}
                      </option>
                    ))}
                    <option value="__new__">＋ 新建分组…</option>
                  </select>
                </div>
                {newGroupOpen ? (
                  <div className="akc-newgroup">
                    <input
                      ref={newGroupInputRef}
                      className="ak-input"
                      placeholder="分组名称（最多 32 字）"
                      value={newGroupName}
                      maxLength={32}
                      onChange={(e) => setNewGroupName(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          createGroupFromInput();
                        } else if (e.key === "Escape") {
                          setNewGroupOpen(false);
                          setNewGroupName("");
                        }
                      }}
                    />
                    <Btn size="xs" variant="primary" onClick={createGroupFromInput}>
                      使用
                    </Btn>
                    <Btn
                      size="xs"
                      variant="ghost"
                      onClick={() => {
                        setNewGroupOpen(false);
                        setNewGroupName("");
                      }}
                    >
                      取消
                    </Btn>
                  </div>
                ) : null}
                <label
                  className="akc-egressrow"
                  title="开启后沙箱接入 egress 网桥（NAT 出网 + DNS），可访问互联网与靶场；关闭则只有内部网络，不能解析域名、不能出网"
                >
                  <input
                    type="checkbox"
                    checked={egress}
                    onChange={(e) => {
                      const v = e.target.checked;
                      setEgress(v);
                      try {
                        localStorage.setItem("artex_pg_egress", v ? "1" : "0");
                      } catch {
                        /* ignore */
                      }
                    }}
                  />
                  <span>允许访问互联网</span>
                  <span className="hint">{egress ? "NAT 出网 + DNS" : "仅内网"}</span>
                </label>
              </div>
            ) : null}
            <div className="akc-sec akc-sec--list">我的会话</div>
            <div className="akc-search">
              <SearchOutlined />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索对话标题或 #ID"
                aria-label="搜索对话"
              />
              {query ? (
                <button type="button" className="akc-search-clear" onClick={() => setQuery("")} title="清除搜索">
                  <CloseOutlined />
                </button>
              ) : null}
            </div>
            {list.length > 0 ? (
              selectionMode ? (
                <div className="akc-rail-meta">
                  <Checkbox
                    checked={allVisibleChecked}
                    onChange={(e) => {
                      if (e.target.checked) setSelectedIds(new Set(allVisibleIds));
                      else setSelectedIds(new Set());
                    }}
                  />
                  <span className="count">{selectedCount > 0 ? `已选 ${selectedCount} 个` : `共 ${filtered.length} 个会话`}</span>
                  {selectedCount > 0 ? (
                    <Btn size="xs" variant="danger" disabled={bulkDeleting} onClick={() => setBulkDeleteOpen(true)}>
                      <DeleteOutlined /> 删除
                    </Btn>
                  ) : null}
                  <Btn size="xs" variant="ghost" onClick={exitSelectionMode}>
                    完成
                  </Btn>
                </div>
              ) : (
                <div className="akc-rail-meta">
                  <span className="count">共 {filtered.length} 个会话</span>
                  <Btn size="xs" variant="ghost" onClick={() => setSelectionMode(true)} disabled={filtered.length === 0}>
                    <FormOutlined /> 多选
                  </Btn>
                </div>
              )
            ) : null}
          </div>
          <div className="akc-rail-list">
            {listErr ? (
              <div className="akc-empty" style={{ color: "var(--ak-danger)" }}>
                加载失败：{listErr}
              </div>
            ) : null}
            {filtered.length === 0 ? (
              <div className="akc-empty">
                {query.trim()
                  ? `没有匹配「${query.trim()}」的对话`
                  : list.length === 0
                    ? "暂无对话。点击「新建对话」启动一台调试沙箱。"
                    : "暂无可显示的会话"}
              </div>
            ) : null}
            {pinnedList.length > 0 ? (
              <>
                <div className="akc-grouphead" style={{ cursor: "default" }}>
                  <PushpinFilled style={{ fontSize: 10 }} />
                  <span>已置顶</span>
                  <span className="gcount">{pinnedList.length}</span>
                </div>
                {pinnedList.map(renderItem)}
              </>
            ) : null}
            {groups.map((g) => {
              const collapsed = collapsedGroups.has(g.key);
              const label = g.key || "未分组";
              const editing = renamingGroup === g.key && Boolean(g.key);
              return (
                <div key={g.key || "__none__"}>
                  {editing ? (
                    <div className="akc-grouphead open akc-grouphead--edit">
                      <span className="caret">
                        <RightOutlined />
                      </span>
                      <input
                        ref={groupRenameInputRef}
                        className="ak-input akc-groupinput"
                        value={groupRenameText}
                        autoFocus
                        maxLength={32}
                        aria-label="分组名称"
                        onChange={(e) => setGroupRenameText(e.target.value)}
                        onBlur={() => void commitGroupRename(g.key)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") {
                            e.preventDefault();
                            void commitGroupRename(g.key);
                          } else if (e.key === "Escape") {
                            setRenamingGroup(null);
                          }
                        }}
                      />
                      <span className="gcount">{g.items.length}</span>
                    </div>
                  ) : (
                    <div className="akc-grouprow">
                      <button
                        type="button"
                        className={collapsed ? "akc-grouphead" : "akc-grouphead open"}
                        onClick={() => toggleGroup(g.key)}
                      >
                        <span className="caret">
                          <RightOutlined />
                        </span>
                        {g.key ? <FolderOutlined className="gico" /> : null}
                        <span className="gname" title={label}>
                          {label}
                        </span>
                        <span className="gcount">{g.items.length}</span>
                      </button>
                      {g.key ? (
                        <span className="akc-group-actions">
                          <Tooltip title="重命名分组">
                            <button
                              type="button"
                              className="akc-iconbtn"
                              aria-label="重命名分组"
                              onClick={() => {
                                setRenamingGroup(g.key);
                                setGroupRenameText(g.key);
                              }}
                            >
                              <EditOutlined />
                            </button>
                          </Tooltip>
                          <Popconfirm
                            title={`解散分组「${g.key}」？`}
                            description="组内会话会移回「未分组」，不会被删除"
                            okText="解散"
                            cancelText="取消"
                            onConfirm={() => clearGroup(g.key)}
                          >
                            <button type="button" className="akc-iconbtn danger" aria-label="解散分组" title="解散分组">
                              <CloseOutlined />
                            </button>
                          </Popconfirm>
                        </span>
                      ) : null}
                    </div>
                  )}
                  {!collapsed || editing ? g.items.map(renderItem) : null}
                </div>
              );
            })}
          </div>
            </>
          )}
        </aside>

        {/* ── 右列：会话视图 ──────────────────────────────────────────────── */}
        <section className="akc-view">
          {!sid ? (
            <div className="akc-empty-state" style={{ flex: 1, justifyContent: "center" }}>
              <img className="akc-empty-art" src={basePath("/assets/illustrations/assistant-orb.svg")} alt="" aria-hidden="true" />
              <span className="ico">
                <RobotOutlined />
              </span>
              <div style={{ fontSize: 15, fontWeight: 600, color: "var(--ak-fg)" }}>Sandbox-PTS 对话调试</div>
              <div style={{ maxWidth: 560, lineHeight: 1.6, textWrap: "balance" } as React.CSSProperties}>
                打开左侧「新会话设置」选择模板、分组与联网策略后点击「新建对话」，即可在一台隔离桌面沙箱里用自然语言指挥 Sandbox 助手；后续指令会延续上下文，实时桌面可随时展开。
              </div>
              <div className="akc-suggests">
                <button type="button" className="akc-suggest" onClick={createSession}>
                  <PlusOutlined /> 用当前模板直接新建（{template || templates?.default || "默认模板"}）
                </button>
              </div>
            </div>
          ) : (
            <>
              <div className="akc-head">
                <RobotOutlined className="h-ico" />
                <span className="akc-head-title" title={activeTitle}>
                  {activeTitle}
                </span>
                {session ? (
                  <button
                    type="button"
                    className="akc-head-key"
                    title="点击复制会话 ID"
                    onClick={() => {
                      const id = session.session_id;
                      const done = () => message.success(`已复制会话 ID ${id}`);
                      if (navigator.clipboard?.writeText) navigator.clipboard.writeText(id).then(done).catch(done);
                      else done();
                    }}
                  >
                    {session.session_id} <CopyOutlined />
                  </button>
                ) : null}
                {session ? <span className="ak-pill">{session.template}</span> : null}
                {session?.group ? (
                  <span className="ak-pill ak-pill--blue" title={`分组：${session.group}`}>
                    <FolderOutlined /> {session.group}
                  </span>
                ) : null}
                {session && expLeft !== null ? (
                  <span
                    className={"akc-ttl" + (expLeft < 120 ? " bad" : expLeft < 300 ? " warn" : "")}
                    title={`沙箱到期时间 ${fmtWhen(expAt)}；到期后自动销毁，可点右侧「续期」重置为 7 天（并发上限满时，空闲的旧会话沙箱会先被回收，历史保留、可重建）`}
                  >
                    <ClockCircleOutlined /> 余 {fmtLeft(expLeft)}
                  </span>
                ) : null}
                {session ? (
                  closed ? (
                    <span className="ak-pill ak-pill--bad">沙箱已回收</span>
                  ) : busy ? (
                    <span className="akc-live">
                      <i />
                      运行中 {fmtElapsed(runElapsed)}
                    </span>
                  ) : (
                    <span className="ak-pill ak-pill--ok">就绪</span>
                  )
                ) : null}
                <div className="akc-head-meta">
                  <span title="对话轮次（Sandbox 助手回答次数）">{turns} 轮</span>
                  <span title="操作步数 / 截图数">
                    {steps.length} 步 · {shots} 张截图
                  </span>
                  {session ? (
                    <Tooltip
                      title={
                        closed
                          ? "沙箱已回收，联网状态随重建恢复"
                          : session.egress
                            ? "已联网：沙箱接入 egress 网络（NAT 出站 + DNS）；点击切换为仅内网"
                            : "仅内网：沙箱只有内部网络、无默认路由，无法解析域名或访问外部；点击开启联网"
                      }
                    >
                      <Btn
                        size="xs"
                        variant="outline"
                        className={session.egress ? "akc-egressbtn on" : "akc-egressbtn"}
                        onClick={toggleEgress}
                        disabled={closed || egressing}
                        aria-label={session.egress ? "已联网，点击切换为仅内网" : "仅内网，点击开启联网"}
                      >
                        {egressing ? <LoadingOutlined /> : <GlobalOutlined />} {session.egress ? "已联网" : "仅内网"}
                      </Btn>
                    </Tooltip>
                  ) : null}
                  {session && !closed ? (
                    <Btn
                      size="xs"
                      variant="outline"
                      onClick={renewSandbox}
                      disabled={renewing}
                      title="续期：重置沙箱有效期（默认 7 天），避免调试中途被回收"
                    >
                      {renewing ? <LoadingOutlined /> : <ClockCircleOutlined />} 续期
                    </Btn>
                  ) : null}
                  <Tooltip title={expandAll ? "收起全部步骤" : "展开全部步骤"}>
                    <button
                      type="button"
                      className="akc-iconbtn"
                      onClick={() => setExpandAll((v) => !v)}
                      disabled={steps.length === 0}
                      aria-label={expandAll ? "收起全部步骤" : "展开全部步骤"}
                    >
                      {expandAll ? <MinusSquareOutlined /> : <PlusSquareOutlined />}
                    </button>
                  </Tooltip>
                  <Tooltip title={closed ? (closedDeskOpen ? "隐藏历史画面" : "显示历史画面（最后一张截图）") : showDesktop ? "隐藏实时桌面" : "显示实时桌面"}>
                    <button
                      type="button"
                      className="akc-iconbtn"
                      onClick={() => (closed ? setClosedDeskOpen((v) => !v) : toggleDesktop())}
                      aria-label={closed ? (closedDeskOpen ? "隐藏历史画面" : "显示历史画面") : showDesktop ? "隐藏实时桌面" : "显示实时桌面"}
                    >
                      <DesktopOutlined />
                    </button>
                  </Tooltip>
                  {!closed ? (
                    <>
                      <Tooltip title="刷新画面（重新连接实时桌面）">
                        <button type="button" className="akc-iconbtn" onClick={refreshView} disabled={!session} aria-label="刷新实时画面">
                          <ReloadOutlined />
                        </button>
                      </Tooltip>
                    </>
                  ) : null}
                  <Dropdown
                    trigger={["click"]}
                    disabled={!session}
                    menu={{
                      items: [
                        { key: "md", icon: <FileTextOutlined />, label: "导出 Markdown 记录" },
                        { key: "json", icon: <CodeOutlined />, label: "导出 JSON 数据" },
                      ],
                      onClick: ({ key }) => exportSession(key as "md" | "json"),
                    }}
                  >
                    <button
                      type="button"
                      className="akc-iconbtn"
                      disabled={!session}
                      title="导出对话记录（Markdown / JSON）"
                      aria-label="导出对话记录"
                    >
                      <DownloadOutlined />
                    </button>
                  </Dropdown>
                </div>
              </div>

              <div className="akc-body">
                <div className="akc-scrollwrap">
                <div
                  className="akc-scroll"
                  ref={scrollRef}
                  onScroll={(e) => {
                    const el = e.currentTarget;
                    const gap = el.scrollHeight - el.scrollTop - el.clientHeight;
                    atBottomRef.current = gap < 80;
                    setShowJump(gap > 160);
                  }}
                >
                  {loadErr && !session ? (
                    <div className="akc-empty-state">
                      <span className="ico" style={{ color: "var(--ak-danger)" }}>
                        <WarningOutlined />
                      </span>
                      <div>加载会话失败：{loadErr}</div>
                    </div>
                  ) : !session ? (
                    <div className="akc-empty-state">
                      <span className="ico">
                        <LoadingOutlined />
                      </span>
                      <div>正在加载会话…</div>
                    </div>
                  ) : (
                    <div className="akc-transcript">
                      {steps.length > 0 ? (
                        <div className="akc-stepfilter" role="group" aria-label="步骤过滤">
                          <span className="akc-sec">步骤过滤</span>
                          {STEP_FILTERS.map((f) => (
                            <button
                              key={f.key}
                              type="button"
                              className={stepFilter === f.key ? "on" : ""}
                              aria-pressed={stepFilter === f.key}
                              onClick={() => setStepFilter(f.key)}
                            >
                              {f.label}
                            </button>
                          ))}
                          <span className="ak-muted" style={{ marginLeft: "auto", fontSize: 12 }}>
                            共 {steps.length} 步
                          </span>
                        </div>
                      ) : null}
                      {messages.length === 0 && !busy ? (
                        <div className="akc-empty-state">
                          <img className="akc-empty-art" src={basePath("/assets/illustrations/assistant-orb.svg")} alt="" aria-hidden="true" />
                          <span className="ico">
                            <RobotOutlined />
                          </span>
                          <div>开始和 Sandbox 助手对话</div>
                          <div className="akc-suggests">
                            {[
                              "查看当前桌面，汇总已打开的窗口与可用工具",
                              "检查当前浏览器页面，整理可见的业务入口与输入点",
                              "在授权靶场中完成一次只读核验，并保留关键截图",
                            ].map((s) => (
                              <button
                                key={s}
                                type="button"
                                className="akc-suggest"
                                onClick={() => {
                                  setText(s);
                                  textareaRef.current?.focus();
                                }}
                              >
                                {s}
                              </button>
                            ))}
                          </div>
                        </div>
                      ) : (
                        renderItems()
                      )}
                    </div>
                  )}
                </div>
                {showJump ? (
                  <button type="button" className="akc-jump" onClick={scrollToBottom} title="回到底部">
                    <ArrowDownOutlined /> 回到底部
                  </button>
                ) : null}
                </div>

                {desktopOn && session ? (
                  <div className={desktopMax ? "akc-desktop akc-desktop--max" : "akc-desktop"}>
                    <div className="akc-desktop-head">
                      <DesktopOutlined />
                      <span className="t">
                        {closed
                          ? "历史画面 · 只读（非实时）"
                          : `实时桌面 · 只读观看${session.sandbox_id ? ` · ${session.sandbox_id}` : ""}`}
                      </span>
                      <span className="r">
                        {closed ? (
                          <Tooltip title="隐藏历史画面">
                            <button type="button" className="akc-iconbtn" onClick={() => setClosedDeskOpen(false)} aria-label="隐藏历史画面">
                              <CloseOutlined />
                            </button>
                          </Tooltip>
                        ) : (
                          <>
                            <Tooltip title="在新窗口打开并接管控制（可操作鼠标键盘；本页保持只读观看）">
                              <button
                                type="button"
                                className="akc-iconbtn"
                                onClick={(e) => {
                                  e.currentTarget.blur(); // 避免按钮保留焦点后回车/空格再次触发
                                  void openControlPage();
                                }}
                                aria-label="在新窗口接管控制"
                              >
                                <UnlockOutlined />
                              </button>
                            </Tooltip>
                            <Tooltip title="刷新画面">
                              <button type="button" className="akc-iconbtn" onClick={refreshView} aria-label="刷新画面">
                                <ReloadOutlined />
                              </button>
                            </Tooltip>
                            <Tooltip title={desktopMax ? "还原大小" : "全屏查看实时桌面"}>
                              <button
                                type="button"
                                className="akc-iconbtn"
                                onClick={() => setDesktopMax((v) => !v)}
                                aria-label={desktopMax ? "还原大小" : "全屏查看实时桌面"}
                              >
                                {desktopMax ? <FullscreenExitOutlined /> : <FullscreenOutlined />}
                              </button>
                            </Tooltip>
                            <Tooltip title="隐藏实时桌面">
                              <button type="button" className="akc-iconbtn" onClick={toggleDesktop} aria-label="隐藏实时桌面">
                                <CloseOutlined />
                              </button>
                            </Tooltip>
                          </>
                        )}
                      </span>
                    </div>
                    <div className="akc-desktop-body">
                      {closed ? (
                        lastShot ? (
                          <div className="akc-desktop-hist">
                            <img src={evidenceUrl(session.run_id, lastShot)} alt="会话最后一张截图（历史画面）" />
                            <span className="badge">历史画面 · 非实时（沙箱已回收）</span>
                          </div>
                        ) : (
                          <div className="akc-desktop-off">该会话的沙箱已回收，且没有留存截图</div>
                        )
                      ) : viewUrl && viewReady ? (
                        <iframe ref={desktopIframeRef} key={viewUrl} title="live desktop" src={viewUrl} />
                      ) : (
                        <div className="akc-desktop-off">
                          <LoadingOutlined /> {viewUrl ? "沙箱正在启动实时桌面，就绪后自动显示…" : "正在连接实时桌面…"}
                        </div>
                      )}
                    </div>
                  </div>
                ) : null}
              </div>

              <div className="akc-composer-wrap">
                <div className={closed ? "akc-composer akc-composer--closed" : "akc-composer"}>
                  <div className="akc-strip">
                    <span className="seg" title={limits?.agent ? `Sandbox 助手 · 引擎 ${limits.agent}` : "Sandbox 助手"}>
                      <RobotOutlined />
                      <span className="trunc">Sandbox 助手</span>
                    </span>
                    <span className="sep" />
                    <span
                      className="seg"
                      title={
                        closed
                          ? "该会话的沙箱已回收"
                          : busy
                            ? "Agent 正在回复，可等待或点击停止"
                            : "可直接输入消息开始对话"
                      }
                    >
                      {closed ? <CloseCircleOutlined /> : busy ? <LoadingOutlined /> : <CheckOutlined />}
                      {closed ? "已回收" : busy ? "运行中" : "就绪"}
                    </span>
                    <span className="right">
                      <span className="seg" title={session?.sandbox_id ? `沙箱 ${session.sandbox_id}` : ""}>
                        <DesktopOutlined />
                        <span className="trunc">{session?.template || "模板"}</span>
                      </span>
                      {session && llmProfiles.length > 0 ? (
                        <LlmProfileInline
                          profiles={llmProfiles}
                          selected={session.llm_profile_id ?? null}
                          onChange={(id) => void changeLlmProfile(id)}
                          disabled={busy || closed || sending}
                          switching={switchingProfile}
                        />
                      ) : null}
                    </span>
                  </div>
                  {closed ? (
                    <div className="akc-revive">
                      <span className="akc-revive-ico">
                        <CloseCircleOutlined />
                      </span>
                      <div className="akc-revive-txt">
                        <b>该会话的沙箱已回收</b>
                        <span>历史消息与步骤仍可查看与导出；重建一台调试沙箱即可继续对话（新桌面为初始状态，历史上下文保留）。</span>
                      </div>
                      <Popconfirm
                        title="重建调试沙箱并继续对话？"
                        description={
                          <div style={{ maxWidth: 300, lineHeight: 1.65 }}>
                            <div>模板：{session?.template || "default"}</div>
                            <div>联网：{session?.egress ? "允许访问互联网（NAT 出网 + DNS）" : "仅内网"}</div>
                            <div>保留：7 天（到期自动回收）</div>
                            {limits && limits.max > 0 ? (
                              <div>
                                并发：{limits.active} / {limits.max}
                                {limits.active >= limits.max ? "（已满，将先回收空闲最久的其他沙箱）" : ""}
                              </div>
                            ) : null}
                            <div>历史消息与步骤保留，新桌面为初始状态。</div>
                          </div>
                        }
                        okText="重建并续聊"
                        cancelText="取消"
                        onConfirm={reviveSandbox}
                      >
                        <Btn variant="primary" className="akc-revive-btn" disabled={reviving}>
                          {reviving ? <LoadingOutlined /> : <ReloadOutlined />} 重建沙箱续聊
                        </Btn>
                      </Popconfirm>
                    </div>
                  ) : (
                    <div className="akc-input">
                      <textarea
                        ref={textareaRef}
                        rows={1}
                        value={text}
                        maxLength={4000}
                        onChange={(e) => setText(e.target.value)}
                        disabled={busy || creating}
                        placeholder={
                          busy
                            ? "Agent 正在回复，可等待或点击右侧按钮停止…"
                            : "输入消息，Enter 发送，Shift+Enter 换行；同会话后续指令携带上下文"
                        }
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                            e.preventDefault();
                            send();
                          }
                        }}
                      />
                      {busy ? (
                        <Tooltip title="停止本次运行">
                          <button type="button" className="akc-iconbtn stop" onClick={stop} disabled={stopping} aria-label="停止本次运行">
                            {stopping ? <LoadingOutlined /> : <StopOutlined />}
                          </button>
                        </Tooltip>
                      ) : (
                        <Tooltip title="发送消息">
                          <button
                            type="button"
                            className="akc-iconbtn send"
                            onClick={send}
                            disabled={!session || closed || sending || !text.trim()}
                            aria-label="发送消息"
                          >
                            {sending ? <LoadingOutlined /> : <ArrowUpOutlined />}
                          </button>
                        </Tooltip>
                      )}
                    </div>
                  )}
                </div>
                <div
                  className="akc-hint"
                    title={`实时画面仅用于查看；对话与历史回合会自动保存。沙箱默认保留 7 天，到期自动销毁并保留历史${templates?.default ? `（默认模板 ${templates.default}）` : ""}`}
                >
                  实时画面只读 · 对话记录自动保存
                  {text.length > 3600 ? ` · ${text.length} / 4000 字` : ""}
                </div>
              </div>
            </>
          )}
        </section>
      </div>

      <Modal
        open={Boolean(moveDialog)}
        title="新建分组并移入"
        onCancel={() => setMoveDialog(null)}
        onOk={() => void confirmMoveNewGroup()}
        okText="确定"
        cancelText="取消"
        width={380}
      >
        <div style={{ fontSize: 12.5, color: "var(--ak-muted-fg)", marginBottom: 8 }}>
          输入分组名称（最多 32 字），该会话会立即移入新分组。
        </div>
        <input
          className="ak-input"
          style={{ width: "100%", height: 34 }}
          autoFocus
          maxLength={32}
          placeholder="例如：客户 A · 复测"
          value={moveDialog?.name || ""}
          onChange={(e) => setMoveDialog((prev) => (prev ? { ...prev, name: e.target.value } : prev))}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              void confirmMoveNewGroup();
            }
          }}
        />
      </Modal>

      <Modal
        open={bulkDeleteOpen}
        title={`删除选中的 ${selectedCount} 个对话？`}
        onCancel={() => setBulkDeleteOpen(false)}
        onOk={deleteSelected}
        okText={bulkDeleting ? "删除中…" : "确认删除"}
        cancelText="取消"
        okButtonProps={{ danger: true, disabled: bulkDeleting || selectedCount === 0 }}
        confirmLoading={bulkDeleting}
      >
        <div style={{ fontSize: 13, color: "var(--ak-muted-fg)", marginBottom: 8 }}>
          对话消息与各自沙箱会一并销毁，此操作不可撤销。
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, maxHeight: 160, overflowY: "auto" }}>
          {list
            .filter((x) => selectedIds.has(x.session_id))
            .slice(0, 30)
            .map((x) => (
              <code key={x.session_id}>{displayTitle(x)}</code>
            ))}
          {selectedCount > 30 ? <span style={{ fontSize: 12 }}>…等 {selectedCount} 个</span> : null}
        </div>
      </Modal>
    </div>
  );
}
