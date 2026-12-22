// 展示映射层：状态 / 结论 / 审计动作 / 步骤动作 / 时间格式统一在此。
// 界面默认中文人类可读文案，原始枚举通过 title（hover）保留。

export type Tone = "ok" | "warn" | "bad" | "blue" | "plain";

const pad = (n: number) => String(n).padStart(2, "0");

/** 本地时间短格式：YYYY-MM-DD HH:mm（可选到秒）。无法解析时原样返回。 */
export function fmtTime(input?: string | number | null, withSeconds = false): string {
  if (input === null || input === undefined || input === "") return "—";
  const d = typeof input === "number" ? new Date(input < 1e12 ? input * 1000 : input) : new Date(input);
  if (Number.isNaN(d.getTime())) return String(input);
  const base = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  return withSeconds ? `${base}:${pad(d.getSeconds())}` : base;
}

/* ── 运行状态（流程/回传层）────────────────────────────────────────────── */

export const STATUS_LABEL: Record<string, string> = {
  delivered: "已回传",
  completed: "已完成",
  delivery_failed: "回传失败",
  failed: "失败",
  timeout: "超时",
  running: "运行中",
  queued: "排队中",
  canceled: "已取消",
  created: "已创建",
};

export function statusLabel(s?: string | null): string {
  if (!s) return "—";
  return STATUS_LABEL[s] || s;
}

/** 流程/回传状态弱化为中性或蓝色，避免与结论的红绿抢注意力。 */
export function statusTone(s?: string | null): Tone {
  if (!s) return "plain";
  if (s === "delivered" || s === "completed") return "blue";
  if (s === "failed" || s === "delivery_failed") return "bad";
  if (s === "timeout" || s === "running" || s === "queued") return "warn";
  return "plain";
}

/* ── 复现结论（强色）──────────────────────────────────────────────────── */

export const OUTCOME_LABEL: Record<string, string> = {
  reproduced: "已复现",
  not_reproduced: "未复现",
  inconclusive: "不确定",
  timeout: "超时",
  error: "错误",
};

export function outcomeLabel(o?: string | null): string {
  if (!o) return "—";
  return OUTCOME_LABEL[o] || o;
}

export function outcomeTone(o?: string | null): Tone {
  if (!o) return "plain";
  if (o === "reproduced") return "ok";
  if (o === "not_reproduced" || o === "error") return "bad";
  if (o === "inconclusive" || o === "timeout") return "warn";
  return "plain";
}

export const OUTCOME_COLORS: Record<string, string> = {
  reproduced: "var(--ak-chart-green)",
  not_reproduced: "var(--ak-chart-red)",
  inconclusive: "var(--ak-chart-amber)",
  timeout: "var(--ak-chart-amber)",
  error: "var(--ak-chart-red)",
};

export const STATUS_COLORS: Record<string, string> = {
  delivered: "var(--ak-chart-blue)",
  completed: "var(--ak-chart-green)",
  delivery_failed: "var(--ak-chart-amber)",
  failed: "var(--ak-chart-red)",
  timeout: "var(--ak-chart-amber)",
  running: "var(--ak-chart-blue)",
  queued: "var(--ak-chart-slate)",
  canceled: "var(--ak-chart-slate)",
};

/* ── 审计动作 ─────────────────────────────────────────────────────────── */

export const ACTION_LABEL: Record<string, string> = {
  "playground.create": "新建调试会话",
  "playground.message": "发送调试指令",
  "playground.stop": "停止运行",
  "playground.patch": "修改调试会话",
  "playground.delete": "删除调试会话",
  "playground.renew": "续期调试沙箱",
  "playground.revive": "重建调试沙箱",
  "playground.egress": "切换联网策略",
  "playground.model": "切换调试模型",
  "playground.control": "控制实时桌面",
  "playground.group.rename": "重命名分组",
  "playground.group.delete": "删除分组",
  "playground.reclaim": "回收空闲沙箱",
  "sandbox.create": "新建沙箱",
  "sandbox.renew": "续期沙箱",
  "sandbox.delete": "销毁沙箱",
  "template.put": "保存模板",
  "template.default": "设为默认模板",
  "template.delete": "删除模板",
  "tools.upload": "上传工具文件",
  "tools.delete": "删除工具文件",
};

export function actionLabel(a?: string | null): string {
  if (!a) return "—";
  return ACTION_LABEL[a] || a;
}

/* ── 步骤动作（Cua ComputerAgent 动作 → 中文摘要）────────────────────────── */

const VERB: Record<string, string> = {
  click: "点击",
  left_click: "点击",
  right_click: "右键点击",
  double_click: "双击",
  triple_click: "三击",
  middle_click: "中键点击",
  keypress: "按键",
  key: "按键",
  hotkey: "组合键",
  type: "输入",
  type_text: "输入",
  wait: "等待",
  sleep: "等待",
  screenshot: "截图",
  scroll: "滚动",
  drag: "拖动",
  mouse_move: "移动鼠标",
  move: "移动鼠标",
  cursor_position: "光标位置",
};

export interface ActSummary {
  /** 中文动词 */
  verb: string;
  /** 参数部分（不含动词） */
  text: string;
}

/** 把单条动作（字符串或对象）转成「中文动词 + 参数」。 */
export function actSummary(a: unknown): ActSummary {
  if (typeof a === "string") {
    const raw = a.trim();
    if (!raw) return { verb: "动作", text: "" };
    const m = raw.match(/^([a-z_]+)\s*(.*)$/i);
    if (m) {
      const v = VERB[m[1].toLowerCase()] || m[1];
      return { verb: v, text: m[2] || "" };
    }
    return { verb: raw, text: "" };
  }
  if (a && typeof a === "object") {
    const o = a as Record<string, unknown>;
    const type = String(o.type ?? o.action ?? o.name ?? "action").toLowerCase();
    let verb = VERB[type] || String(o.type ?? o.action ?? o.name ?? "动作");
    if (type === "click" && String(o.button || "") === "right") verb = "右键点击";
    let text = "";
    if (o.text !== undefined) text = `"${String(o.text).slice(0, 100)}"`;
    else if (o.keys !== undefined) text = Array.isArray(o.keys) ? o.keys.join("+") : String(o.keys);
    else if (o.key !== undefined) text = String(o.key);
    else if (o.x !== undefined && o.y !== undefined) text = `(${o.x}, ${o.y})`;
    else if (o.dy !== undefined || o.scroll_y !== undefined) text = `dy=${o.dy ?? o.scroll_y}`;
    else if (Array.isArray(o.path)) text = `path ${o.path.length} pts`;
    else if (o.ms !== undefined) text = `${o.ms} ms`;
    else {
      const { type: _t, action: _a, ...rest } = o;
      const s = JSON.stringify(rest);
      text = s && s !== "{}" ? s.slice(0, 100) : "";
    }
    return { verb, text };
  }
  return { verb: "动作", text: String(a ?? "") };
}

/** 一行中文摘要，如「右键点击 (640, 320)」「按键 ctrl+l」。 */
export function actLine(a: unknown): string {
  const s = actSummary(a);
  return s.text ? `${s.verb} ${s.text}` : s.verb;
}

/* ── 错误文案 ─────────────────────────────────────────────────────────── */

/** 把原始错误转成「原因 + 下一步」，原始串保留给二级展开。 */
export function humanizeError(raw?: string | null): { text: string; raw: string; known: boolean } {
  const r = String(raw ?? "").trim();
  if (!r) return { text: "", raw: "", known: false };
  const m = r.match(/unknown key\s+"([^"]+)"/i);
  if (m) {
    return {
      text: `环境初始化失败：不支持按键 ${m[1].toUpperCase()}。请检查操作序列，或改用受支持的按键组合。`,
      raw: r,
      known: true,
    };
  }
  if (/timeout|timed out/i.test(r)) return { text: "执行超时：未在限定时间内完成，请查看步骤时间线确认卡在哪一步。", raw: r, known: true };
  if (/not found|no such/i.test(r)) return { text: `目标或资源不存在：${r}`, raw: r, known: true };
  return { text: `执行异常：${r}`, raw: r, known: false };
}

/* ── 时长（秒 → 人类可读）────────────────────────────────────────────── */

export function fmtTtl(sec?: number | string | null): string {
  const s = Number(sec);
  if (!Number.isFinite(s) || s <= 0) return "—";
  if (s % 86400 === 0) return `${s / 86400} 天`;
  if (s % 3600 === 0) return `${s / 3600} 小时`;
  if (s % 60 === 0) return `${s / 60} 分钟`;
  return `${s} 秒`;
}
