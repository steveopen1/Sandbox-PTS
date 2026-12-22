/**
 * theme.ts：Sandbox-PTS 实时跟随 ALKAID 主平台的亮/暗主题。
 *
 * ALKAID 把用户选择（light / dark / system）写在同源、path=/ 的 Cookie
 * `theme_mode` 中（见 web/src/lib/preferences/preferences-config.ts 与
 * preferences-storage.ts；默认 light，有效期 7 天）。Cookie 的写操作不会触发
 * storage 事件，主平台也没有广播主题变更，因此这里用轻量轮询 + 焦点/可见性恢复
 * 读取同一 Cookie；system 模式再用 matchMedia 监听操作系统主题。
 *
 * 本文件只读取主平台偏好，绝不写 Cookie，也不在 Sandbox-PTS 里另设主题开关。
 */
export type ThemeMode = "light" | "dark" | "system";
export type ThemeName = "light" | "dark";

const THEME_COOKIE = "theme_mode";
const DEFAULT_MODE: ThemeMode = "light";
const POLL_MS = 500;

function normalizeMode(raw: string | null | undefined): ThemeMode {
  const value = (raw || "").trim().toLowerCase();
  return value === "light" || value === "dark" || value === "system" ? value : DEFAULT_MODE;
}

/** 读取 ALKAID 写入的原始主题模式（light/dark/system）。无 Cookie 或非法值回退 light。 */
export function readThemeMode(): ThemeMode {
  try {
    for (const part of document.cookie.split(";")) {
      const item = part.trim();
      const eq = item.indexOf("=");
      if (eq < 0 || item.slice(0, eq) !== THEME_COOKIE) continue;
      try {
        return normalizeMode(decodeURIComponent(item.slice(eq + 1)));
      } catch {
        return normalizeMode(item.slice(eq + 1));
      }
    }
  } catch {
    /* Cookie 不可读时按 ALKAID 默认 light */
  }
  return DEFAULT_MODE;
}

export function systemTheme(): ThemeName {
  try {
    return window.matchMedia?.("(prefers-color-scheme: dark)")?.matches ? "dark" : "light";
  } catch {
    return "light";
  }
}

/** 解析为最终渲染主题（system 用操作系统 prefers-color-scheme 解析）。 */
export function resolveTheme(mode: ThemeMode = readThemeMode()): ThemeName {
  if (mode === "system") return systemTheme();
  return mode === "dark" ? "dark" : "light";
}

function apply(mode: ThemeMode, resolved: ThemeName): void {
  const root = document.documentElement;
  root.setAttribute("data-theme-mode", mode);
  root.setAttribute("data-theme", resolved);
  root.setAttribute("data-theme-preset", "abyss");
  root.classList.toggle("dark", resolved === "dark");
  root.style.colorScheme = resolved;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", resolved === "dark" ? "#0a0f1a" : "#fdfeff");
}

/**
 * 开始同步。立即应用一次当前解析结果；之后当 Cookie 的 mode 或 system 的解析结果
 * 变化时应用 DOM 并通知 React 重新配置 Ant Design。返回清理函数。
 */
export function watchParentTheme(onChange: (theme: ThemeName) => void): () => void {
  let lastMode = readThemeMode();
  let lastResolved = resolveTheme(lastMode);
  apply(lastMode, lastResolved);

  const sync = () => {
    const mode = readThemeMode();
    const resolved = resolveTheme(mode);
    if (mode === lastMode && resolved === lastResolved) return;
    lastMode = mode;
    lastResolved = resolved;
    apply(mode, resolved);
    onChange(resolved);
  };

  let media: MediaQueryList | null = null;
  try {
    media = window.matchMedia("(prefers-color-scheme: dark)");
    media.addEventListener?.("change", sync);
  } catch {
    media = null;
  }

  const timer = window.setInterval(sync, POLL_MS);
  const onVisible = () => {
    if (document.visibilityState === "visible") sync();
  };
  window.addEventListener("focus", sync);
  window.addEventListener("storage", sync);
  document.addEventListener("visibilitychange", onVisible);

  return () => {
    window.clearInterval(timer);
    media?.removeEventListener?.("change", sync);
    window.removeEventListener("focus", sync);
    window.removeEventListener("storage", sync);
    document.removeEventListener("visibilitychange", onVisible);
  };
}
