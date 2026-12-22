import { useEffect, useMemo, useState } from "react";
import { App as AntApp, Popconfirm, Upload } from "antd";
import { CloudUploadOutlined, DeleteOutlined, FileOutlined, FolderOpenOutlined, FolderOutlined, InboxOutlined, SearchOutlined } from "../icons";
import { api } from "../api";
import type { ToolFile, ToolsResp } from "../types";
import { Btn, Card, DataTable, PageHeader, Pill } from "../ui";
import type { Col } from "../ui";
import { fmtTime } from "../labels";

function fmtSize(n: number): string {
  const u = ["B", "KB", "MB", "GB"];
  let i = 0;
  let v = Number(n || 0);
  while (v >= 1024 && i < u.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v.toFixed(i ? 1 : 0)} ${u[i]}`;
}

export default function ToolsPage({ tick }: { tick: number }) {
  const { message } = AntApp.useApp();
  const [data, setData] = useState<ToolsResp | null>(null);
  const [err, setErr] = useState("");
  const [dir, setDir] = useState("");
  const [query, setQuery] = useState("");
  const [uploading, setUploading] = useState(0);

  const load = () => {
    api<ToolsResp>("/api/admin/tools")
      .then((d) => {
        setData(d);
        setErr("");
      })
      .catch((e) => setErr(String(e?.message || e)));
  };
  useEffect(load, [tick]);

  const del = async (path: string) => {
    try {
      await api(`/api/admin/tools?path=${encodeURIComponent(path)}`, { method: "DELETE" });
      message.success(`已删除 ${path}`);
      load();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const files = data?.files || [];
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return files;
    return files.filter((f) => f.path.toLowerCase().includes(q));
  }, [files, query]);

  const totalBytes = useMemo(() => files.reduce((s, f) => s + (f.size || 0), 0), [files]);
  const dirCount = data?.directories
    ? data.directories.length
    : new Set(files.map((f) => (f.path.includes("/") ? f.path.split("/").slice(0, -1).join("/") : "（根目录）"))).size;

  const cols: Col<ToolFile>[] = [
    {
      key: "path",
      title: "路径（相对工具库）",
      render: (r) => (
        <span className="ak-row" style={{ gap: 6 }}>
          <FileOutlined style={{ color: "var(--ak-muted-fg)" }} />
          <code>{r.path}</code>
        </span>
      ),
    },
    { key: "size", title: "大小", width: 110, align: "right", render: (r) => <span className="ak-mono">{fmtSize(r.size)}</span> },
    {
      key: "mtime",
      title: "修改时间",
      width: 190,
      render: (r) => (
        <span className="ak-muted" style={{ fontSize: 12.5 }} title={r.mtime ? new Date(r.mtime * 1000).toISOString() : ""}>
          {r.mtime ? fmtTime(r.mtime) : ""}
        </span>
      ),
    },
    {
      key: "actions",
      title: "操作",
      align: "right",
      width: 100,
      render: (r) => (
        <Popconfirm
          title={`删除 ${r.path}？`}
          description="删除后沙箱内立即不可读；Agent 下一回合的工具清单将不再包含它"
          okText="删除"
          cancelText="取消"
          okButtonProps={{ danger: true }}
          onConfirm={() => del(r.path)}
        >
          <Btn size="xs" variant="danger">
            <DeleteOutlined /> 删除
          </Btn>
        </Popconfirm>
      ),
    },
  ];

  return (
    <>
      <PageHeader
        title="工具与字典"
        description="上传到团队工具库的文件会以只读方式共享给每个沙箱，Sandbox 助手在每个新回合开始前自动获取最新文件清单"
        actions={
          <Pill>
            {files.length} 个文件 · {fmtSize(totalBytes)}
          </Pill>
        }
      />
      {err ? (
        <Card pad>
          <span style={{ color: "var(--ak-danger)", fontSize: 13 }}>加载失败：{err}</span>
        </Card>
      ) : null}

      <div className="ak-stack">
        <Card
          title="上传到工具库"
          icon={<CloudUploadOutlined />}
          desc={
            <span title={`宿主目录 ${data?.host_dir || data?.dir || "（未配置）"}`}>
              上传后沙箱立即可读，Agent 在下一回合自动发现。适合放置字典、PoC 脚本与已获授权的可执行工具。
            </span>
          }
          extra={<Pill>{uploading > 0 ? `上传中 ${uploading} 个…` : "支持多文件 / 拖拽"}</Pill>}
        >
          <div className="ak-row" style={{ gap: 10, alignItems: "flex-end" }}>
            <label className="ak-field" style={{ width: 240, maxWidth: "100%" }}>
              <span>
                <FolderOutlined /> 子目录（可选）
              </span>
              <input
                className="ak-input"
                placeholder="如 wordlists / poc / 留空为根目录"
                value={dir}
                onChange={(e) => setDir(e.target.value)}
              />
            </label>
            <span className="ak-chart-note" style={{ paddingBottom: 6 }}>
              文件会落到 <code>{data?.mount || "/opt/tools"}/{dir.trim() ? `${dir.trim().replace(/^\/+|\/+$/g, "")}/` : ""}</code>
            </span>
          </div>
          <div className="ak-upload" style={{ marginTop: 10 }}>
            <Upload.Dragger
              multiple
              showUploadList={false}
              customRequest={async (options) => {
                const { file, onSuccess, onError } = options;
                setUploading((n) => n + 1);
                try {
                  const fd = new FormData();
                  fd.append("file", file as File);
                  if (dir.trim()) fd.append("dir", dir.trim());
                  const res = await api("/api/admin/tools/upload", { method: "POST", body: fd });
                  onSuccess?.(res);
                  const out = res as { executable?: boolean; sha256?: string } | null;
                  const hash = out?.sha256 ? ` · SHA-256 ${out.sha256.slice(0, 12)}…` : "";
                  message.success(`已上传 ${(file as File).name}（${out?.executable ? "可执行工具" : "数据文件"}${hash}）；Agent 将在下一回合自动发现`);
                  load();
                } catch (e: any) {
                  message.error(e.message);
                  onError?.(e);
                } finally {
                  setUploading((n) => Math.max(0, n - 1));
                }
              }}
            >
              <p className="ant-upload-drag-icon">
                <InboxOutlined />
              </p>
              <p className="ant-upload-text">点击选择文件，或将文件拖到此处上传</p>
              <p className="ant-upload-hint">支持拖拽与批量上传，同名文件会安全替换。请只上传已获授权的可信文件。</p>
            </Upload.Dragger>
          </div>
          <div className="ak-row" style={{ gap: 8, marginTop: 2 }}>
            <span className="ak-chart-note">
              共 {files.length} 个文件 · {fmtSize(totalBytes)} · {dirCount} 个目录
            </span>
          </div>
        </Card>

        <Card
          title="工具库"
          icon={<FolderOpenOutlined />}
          desc="字典、PoC 脚本与可执行工具统一管理；Sandbox 助手每回合自动获取最新清单。可执行工具不会自动进行安全扫描，请仅上传经确认可信的来源。"
          extra={<Pill>{filtered.length} / {files.length}</Pill>}
        >
          <div className="ak-toolbar" style={{ marginBottom: 8 }}>
            <span className="ak-searchbox" style={{ width: 280, maxWidth: "100%" }}>
              <SearchOutlined />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="按路径过滤，如 wordlists"
                aria-label="过滤工具文件"
              />
            </span>
          </div>
          <DataTable<ToolFile>
            columns={cols}
            rows={filtered}
            rowKey={(r) => r.path}
            pageSize={10}
            loading={data === null && !err}
            empty={query.trim() ? "没有匹配的文件" : "暂无文件，点击或拖拽文件到上方区域即可上传"}
          />
        </Card>
      </div>
    </>
  );
}
