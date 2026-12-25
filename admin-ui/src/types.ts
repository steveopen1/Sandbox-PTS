export interface Template {
  name: string;
  image: string;
  description: string;
}

export interface TemplatesResp {
  default: string;
  templates: Template[];
  file?: string | null;
}

export interface DockerImage {
  id: string;
  tags: string[];
  size: number;
  created: string;
}

export interface Sandbox {
  sandbox_id: string;
  run_id: string;
  template: string;
  image: string;
  status: string;
  created_at: number;
  expires_at: number;
  provider: string;
  owner?: string;
  pooled?: boolean;
  vnc_host?: string;
  vnc_port?: number;
  cpu_pct?: number;
  mem_mb?: number;
}

export interface ToolFile {
  path: string;
  size: number;
  mtime: number;
}

export interface ToolsResp {
  dir: string;
  host_dir?: string | null;
  mount: string;
  files: ToolFile[];
  directories?: string[];
}

export interface Overview {
  sandbox: {
    ok: boolean;
    provider: string;
    active: number;
    docker_ok: boolean | null;
    templates?: { default: string; count: number } | null;
    tools_dir?: string | null;
    max_active?: number | null;
    pool?: { size: number; template: string | null; ready: number } | null;
  };
  templates: TemplatesResp;
  tools: { dir?: string; host_dir?: string | null; mount?: string; count: number };
  runs: { total: number; by_status: Record<string, number> };
  gateway: { nats_connected: boolean; demo_mode: boolean; admin_key_separate?: boolean };
  planner: { planner: string; llm_model: string };
  playground?: number;
  audit_count?: number;
}

export interface RunSummary {
  run_id: string;
  event_id: string;
  status: string;
  outcome: string | null;
  title: string | null;
  severity: string | null;
  target: string | null;
  template: string | null;
  steps: number;
  delivered: boolean;
  error: string | null;
  created_at: string;
  updated_at: string;
}

export interface Step {
  seq: number;
  thought?: string;
  caption?: string;
  actions?: unknown[];
  results?: unknown;
  screenshot?: { file: string; sha256?: string } | null;
  at?: string;
}

export interface RunDetail {
  run_id: string;
  event_id: string;
  status: string;
  outcome: string | null;
  delivered?: boolean;
  target: unknown;
  vulnerability: { title?: string; summary?: string; severity?: string } | null;
  policy: Record<string, unknown> | null;
  sandbox: { id: string; vnc_host: string; vnc_port: number } | null;
  sandbox_live: boolean;
  steps: Step[];
  result: {
    outcome?: string;
    confidence?: number | null;
    summary?: string | null;
    artifacts?: { recording?: { file: string; bytes?: number; duration_s?: number; fps?: number; sha256?: string } };
    [k: string]: unknown;
  } | null;
  artifacts: { recording?: { file: string; bytes?: number; duration_s?: number; fps?: number; sha256?: string } | null };
  error: string | null;
  created_at: string;
  updated_at: string;
  evidence_files: { name: string; size: number; mtime: number; kind: string }[];
}

export interface AuditEntry {
  id: number;
  ts: string;
  actor: string;
  action: string;
  detail: unknown;
}

export interface PlaygroundMessage {
  role: "user" | "assistant";
  text: string;
  outcome?: string;
  cancelled?: boolean;
  seq_from?: number;
  seq_to?: number;
  at?: string;
}

export interface LLMProfileOption {
  id: string;
  name: string;
  format: string;
  model: string;
  is_default: boolean;
}

export interface PlaygroundSession {
  session_id: string;
  run_id: string;
  sandbox_id: string;
  template: string;
  image: string;
  status: string;
  title?: string;
  pinned?: boolean;
  group?: string;
  egress?: boolean;
  llm_profile_id?: string | null;
  reclaimed?: string[];
  busy: boolean;
  cancelled?: boolean;
  messages: PlaygroundMessage[];
  steps: Step[];
  created_at: number;
  expires_at?: number | null;
  view_url: string | null;
}

export interface PlaygroundSessionLite {
  session_id: string;
  template: string;
  image?: string;
  title?: string;
  pinned?: boolean;
  group?: string;
  first_message?: string;
  status: string;
  busy: boolean;
  messages: number;
  steps: number;
  created_at: number;
  last_at?: number | null;
  expires_at?: number | null;
}
