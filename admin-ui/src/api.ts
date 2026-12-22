// 控制台 API 层：登录态完全沿用 ALKAID（同主机 cookie alkaid_token / 同源 ALKAID 反代），
// 浏览器端不再保存或提交任何 API Key（密钥只用于 ALKAID 服务端 ↔ 网关的内部调用）。
const BASE = (import.meta.env.BASE_URL || "/sandbox-pts/").replace(/\/+$/, "");
let sso = false;

export function isSso(): boolean {
  return sso;
}

export function setSso(v: boolean): void {
  sso = v;
}

/** 控制台内的绝对路径（path 以 /api/... 开头），统一挂到 BASE 之下。 */
export function basePath(path: string): string {
  return `${BASE}${path.startsWith("/") ? path : `/${path}`}`;
}

/** 站点根（品牌链接等）。 */
export function homePath(): string {
  return `${BASE}/`;
}

/** 需要 ALKAID 登录的媒体/事件 URL（cookie 鉴权；经 ALKAID 反代或网关直连都成立）。 */
export function withKey(path: string): string {
  return basePath(path);
}

export function evidenceUrl(runId: string, file: string): string {
  return withKey(`/api/v1/runs/${encodeURIComponent(runId)}/evidence/${encodeURIComponent(file)}`);
}

type ApiOpts = RequestInit & { json?: unknown };

export async function api<T = unknown>(path: string, opts: ApiOpts = {}): Promise<T> {
  const headers: Record<string, string> = { ...((opts.headers as Record<string, string>) || {}) };
  let body: BodyInit | null | undefined = opts.body as BodyInit | null | undefined;
  if (opts.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.json);
  }
  const resp = await fetch(basePath(path), { credentials: "same-origin", cache: "no-store", ...opts, headers, body });
  let data: unknown = null;
  try {
    data = await resp.json();
  } catch {
    data = null;
  }
  if (!resp.ok) {
    const detail = (data as { detail?: unknown } | null)?.detail;
    const msg = typeof detail === "string" ? detail : detail ? JSON.stringify(detail) : resp.statusText;
    throw new Error(`${resp.status} ${msg}`);
  }
  return data as T;
}
