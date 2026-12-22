import { useEffect, useMemo, useState } from "react";
import { App as AntApp, AutoComplete, Form, Input, Modal, Popconfirm } from "antd";
import {
  AppstoreAddOutlined,
  CheckCircleOutlined,
  CopyOutlined,
  DeleteOutlined,
  DeploymentUnitOutlined,
  EditOutlined,
  LoadingOutlined,
  PlayCircleOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
  StarOutlined,
} from "../icons";
import { api } from "../api";
import type { DockerImage, Template, TemplatesResp } from "../types";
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

interface TplForm {
  name: string;
  image: string;
  description: string;
}

export default function TemplatesPage({ tick, go }: { tick: number; go?: (key: string) => void }) {
  const { message } = AntApp.useApp();
  const [data, setData] = useState<TemplatesResp | null>(null);
  const [images, setImages] = useState<DockerImage[]>([]);
  const [err, setErr] = useState("");
  const [imgQuery, setImgQuery] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Template | null>(null);
  const [form, setForm] = useState<TplForm>({ name: "", image: "", description: "" });
  const [busy, setBusy] = useState(false);

  const load = () => {
    Promise.all([api<TemplatesResp>("/api/admin/templates"), api<DockerImage[]>("/api/admin/images")])
      .then(([t, imgs]) => {
        setData(t);
        setImages(imgs || []);
        setErr("");
      })
      .catch((e) => setErr(String(e?.message || e)));
  };

  useEffect(load, [tick]);

  const imageTags = useMemo(() => {
    const tags = images.flatMap((i) => i.tags || []);
    return Array.from(new Set(tags));
  }, [images]);

  const imageOptions = useMemo(
    () => imageTags.map((t) => ({ value: t })),
    [imageTags],
  );

  const filteredImages = useMemo(() => {
    const q = imgQuery.trim().toLowerCase();
    if (!q) return images;
    return images.filter((i) => `${(i.tags || []).join(" ")} ${i.id} ${i.size}`.toLowerCase().includes(q));
  }, [images, imgQuery]);

  const openCreate = (presetImage = "") => {
    setEditing(null);
    setForm({ name: "", image: presetImage, description: "" });
    setModalOpen(true);
  };

  const openEdit = (t: Template) => {
    setEditing(t);
    setForm({ name: t.name, image: t.image, description: t.description || "" });
    setModalOpen(true);
  };

  const save = async () => {
    const name = form.name.trim();
    const image = form.image.trim();
    if (!name || !image) {
      message.warning("模板名与镜像必填");
      return;
    }
    setBusy(true);
    try {
      await api(`/api/admin/templates/${encodeURIComponent(name)}`, {
        method: "PUT",
        json: { image, description: form.description.trim() },
      });
      message.success(`${editing ? "已更新" : "已新增"}模板：${name}`);
      setModalOpen(false);
      load();
    } catch (e: any) {
      message.error(e.message);
    }
    setBusy(false);
  };

  const setDefault = async (tpl: string) => {
    try {
      await api(`/api/admin/templates/${encodeURIComponent(tpl)}/default`, { method: "POST" });
      message.success(`已设为默认模板：${tpl}`);
      load();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const remove = async (tpl: string) => {
    try {
      await api(`/api/admin/templates/${encodeURIComponent(tpl)}`, { method: "DELETE" });
      message.success(`已删除模板：${tpl}`);
      load();
    } catch (e: any) {
      message.error(e.message);
    }
  };

  const copyText = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      message.success("已复制镜像名");
    } catch {
      message.info(text);
    }
  };

  const imgCols: Col<DockerImage>[] = [
    {
      key: "tags",
      title: "Tags",
      render: (r) => (
        <span className="ak-row" style={{ gap: 6 }}>
          <code>{(r.tags || []).join(", ")}</code>
          {(r.tags || []).length ? (
            <button type="button" className="akc-iconbtn" title="复制镜像名" onClick={() => copyText((r.tags || [])[0])}>
              <CopyOutlined />
            </button>
          ) : null}
        </span>
      ),
    },
    { key: "id", title: "ID", width: 110, render: (r) => <span className="ak-mono ak-muted">{r.id}</span> },
    { key: "size", title: "大小", width: 100, render: (r) => fmtSize(r.size) },
    { key: "created", title: "创建", width: 160, render: (r) => <span className="ak-muted" style={{ fontSize: 12.5 }} title={r.created}>{fmtTime(r.created)}</span> },
    {
      key: "actions",
      title: "",
      align: "right",
      width: 110,
      render: (r) => (
        <Btn size="xs" disabled={!(r.tags || []).length} onClick={() => openCreate((r.tags || [])[0])}>
          <PlusOutlined /> 用此镜像
        </Btn>
      ),
    },
  ];

  const templates = data?.templates || [];

  return (
    <>
      <PageHeader
        title="模板 / 镜像"
        description="选择复现任务使用的沙箱模板；default 为默认模板，未知模板会自动回落到默认模板"
        actions={
          <>
            <Btn size="sm" onClick={load}>
              <ReloadOutlined /> 刷新
            </Btn>
            <Btn size="sm" variant="primary" onClick={() => openCreate()}>
              <PlusOutlined /> 新增模板
            </Btn>
          </>
        }
      />
      {err ? (
        <Card pad>
          <span style={{ color: "var(--ak-danger)", fontSize: 13 }}>加载失败：{err}</span>
        </Card>
      ) : null}

      <div className="ak-stack">
        <Card
          title="沙箱模板"
          icon={<AppstoreAddOutlined />}
          desc="设置复现任务可使用的沙箱环境；default 为默认模板，可按场景选择 Kali 或通用桌面"
          extra={<Pill>{templates.length} 个模板</Pill>}
        >
          {data === null && !err ? (
            <div className="ak-empty">
              <span className="ak-empty-ico">
                <LoadingOutlined spin />
              </span>
              <div>加载中…</div>
            </div>
          ) : templates.length === 0 ? (
            <div className="ak-empty-cta">
              <span className="ico">
                <AppstoreAddOutlined />
              </span>
              <div>暂无模板。点击「新增模板」把本机 Docker 镜像登记为沙箱模板。</div>
              <Btn size="sm" variant="primary" onClick={() => openCreate()}>
                <PlusOutlined /> 新增模板
              </Btn>
            </div>
          ) : (
            <div className="ak-tpl-grid">
              {templates.map((t) => {
                const isDefault = t.name === data?.default;
                return (
                  <div key={t.name} className={isDefault ? "ak-tpl-card default" : "ak-tpl-card"}>
                    <div className="ak-tpl-head">
                      <AppstoreAddOutlined style={{ color: "var(--ak-link)" }} />
                      <span className="ak-tpl-name" title={t.name}>
                        {t.name}
                      </span>
                      {isDefault ? <Pill tone="ok">默认</Pill> : null}
                    </div>
                    <div className="ak-tpl-img" title={t.image}>
                      {t.image || "—"}
                    </div>
                    <div className="ak-tpl-desc">{t.description || "—"}</div>
                    <div className="ak-tpl-foot">
                      {isDefault ? (
                        <Pill tone="ok">
                          <CheckCircleOutlined /> 生效中
                        </Pill>
                      ) : (
                        <Btn size="xs" onClick={() => setDefault(t.name)}>
                          <StarOutlined /> 设为默认
                        </Btn>
                      )}
                      <Btn
                        size="xs"
                        title={`用模板 ${t.name} 新建对话调试会话`}
                        onClick={() => {
                          try {
                            sessionStorage.setItem("artex_pg_template", t.name);
                          } catch {
                            /* ignore */
                          }
                          go?.("playground");
                        }}
                      >
                        <PlayCircleOutlined /> 调试
                      </Btn>
                      <Btn size="xs" onClick={() => openEdit(t)}>
                        <EditOutlined /> 编辑
                      </Btn>
                      {!isDefault ? (
                        <span style={{ marginLeft: "auto" }}>
                          <Popconfirm title={`删除模板 ${t.name}？`} okText="删除" cancelText="取消" okButtonProps={{ danger: true }} onConfirm={() => remove(t.name)}>
                            <Btn size="xs" variant="danger">
                              <DeleteOutlined /> 删除
                            </Btn>
                          </Popconfirm>
                        </span>
                      ) : null}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </Card>

        <Card
          title="已批准的沙箱基础镜像"
          icon={<DeploymentUnitOutlined />}
          desc="仅显示允许用于沙箱模板的基础镜像，不展示宿主机其他 Docker 镜像"
          extra={<Pill>{images.length} 个镜像</Pill>}
        >
          <div className="ak-toolbar" style={{ marginBottom: 8 }}>
            <span className="ak-searchbox" style={{ width: 280, maxWidth: "100%" }}>
              <SearchOutlined />
              <input
                value={imgQuery}
                onChange={(e) => setImgQuery(e.target.value)}
            placeholder="搜索基础镜像"
                aria-label="过滤镜像"
              />
            </span>
            <span className="ak-chart-note">显示 {filteredImages.length} / {images.length}</span>
          </div>
          <DataTable<DockerImage>
            columns={imgCols}
            rows={filteredImages}
            rowKey={(r) => r.id}
            pageSize={8}
            loading={data === null && !err}
            empty="无匹配镜像"
          />
        </Card>
      </div>

      <Modal
        open={modalOpen}
        title={editing ? `编辑模板 · ${editing.name}` : "新增模板"}
        onCancel={() => setModalOpen(false)}
        onOk={save}
        okText={busy ? "保存中…" : editing ? "保存修改" : "创建模板"}
        cancelText="取消"
        confirmLoading={busy}
        destroyOnClose
      >
        <Form layout="vertical" style={{ marginTop: 8 }}>
          <Form.Item label="模板名" required extra={editing ? "模板名创建后不可修改；如需改名请新建后删除旧模板" : "如 kali / desktop / default"}>
            <Input
              value={form.name}
              disabled={Boolean(editing)}
              placeholder="如 desktop"
              maxLength={40}
              onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))}
              onPressEnter={save}
            />
          </Form.Item>
          <Form.Item label="容器镜像" required extra="必须是本机存在的 Docker 镜像（带 tag）">
            <AutoComplete
              value={form.image}
              options={imageOptions}
              onChange={(v) => setForm((f) => ({ ...f, image: v }))}
              placeholder="如 artex/sandbox-kali:dev"
              style={{ width: "100%" }}
              filterOption={(input, opt) => (opt?.value || "").toLowerCase().includes(input.toLowerCase())}
            />
          </Form.Item>
          <Form.Item label="说明（可选）">
            <Input.TextArea
              value={form.description}
              rows={2}
              placeholder="展示在 ALKAID 面板的模板下拉里"
              onChange={(e) => setForm((f) => ({ ...f, description: e.target.value }))}
            />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}
