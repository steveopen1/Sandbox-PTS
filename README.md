<div align="center">

# Sandbox-PTS

**ALKAID 的配套隔离桌面复现平台**

接收 ALKAID 的漏洞复现任务，在独立的桌面沙箱里执行、观看、留证并回传。

[![Companion](https://img.shields.io/badge/companion-steveopen1%2FALKAID-1f6feb)](https://github.com/steveopen1/ALKAID)
[![Release](https://img.shields.io/github/v/release/steveopen1/Sandbox-PTS?display_name=tag&sort=semver)](https://github.com/steveopen1/Sandbox-PTS/releases)
[![License](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE)

</div>

> [!WARNING]
> 仅用于已获书面授权的安全测试、自有系统与隔离靶场。沙箱本身不能替代目标授权、隔离策略和人工判断。

## 是什么

Sandbox-PTS 是
[ALKAID](https://github.com/steveopen1/ALKAID) 的桌面复现配套组件，解决
“AI 已经判断出漏洞，但需要可观察、可保留证据的桌面动作来证明它”的问题。

```
ALKAID finding
     │  vuln.found event / reproducer agent
     ▼
Sandbox-PTS gateway ── report-agent ── isolated Docker desktop sandbox
     │                                      │ Cua ComputerAgent
     │                                      ▼
     │                            screenshots / recording / steps
     ▼
实时桌面（noVNC） · 结论回调 · 证据留档 · 管理台
```

### 主要能力

- **事件接入**：`artex.vuln.found/v1` JSON Schema，幂等 `event_id`、策略与 `repro_hint`。
- **隔离桌面**：Debian / Kali 桌面镜像，Xvfb + XFCE + noVNC，默认内部网络。
- **Cua ComputerAgent**：截图、点击、输入、终端、文件与工具目录感知，闭环执行多步复现。
- **实时与回放**：实时桌面、截图时间线、整屏录屏与 MP4 回放。
- **可追溯交付**：步骤、截图、录屏、结论、置信度、摘要与 HMAC 回调。
- **对话调试台**：可对话式操作沙箱，按会话选择 LLM profile，支持真实模型切换。
- **管理台**：概览、模板/镜像、工具库、沙箱、运行、审计与暗/亮主题。
- **SSO 配套**：挂载 ALKAID 的 `jwt.key` 后，同源 `/sandbox-pts/` 控制台沿用 ALKAID 登录态。

## 价值场景：让桌面复现成为可看见的证据

> 下面三张图来自一次**真实的临时 Kali 演示会话**：任务只在隔离沙箱内执行只读打印命令，演示后临时会话、沙箱与测试审计均已删除。对话截图中的容量数字为展示过滤的合成值，不包含真实客户、目标或业务记录。

### 1. 一句自然语言指令，Sandbox 助手直接操控 Kali

操作者只描述目标；ComputerAgent 自己打开 Terminal、输入命令、观察屏幕并回报结果。

<p align="center">
  <a href="docs/images/demo-kali-control-chat.png"><img src="docs/images/demo-kali-control-chat.png" alt="Sandbox-PTS 对话操控真实 Kali 桌面（临时演示会话）" width="100%"></a>
</p>

### 2. 每一步都有可追溯的桌面截图证据

同一次临时 Kali 会话第9步由 CUA 回传的真实桌面截图：终端中可见 `printf 'SANDBOX-PTS DEMO READY\n'` 的执行结果，命令与回显保留在屏幕上。不是文字日志，而是用户能直接核验的桌面证据。

<p align="center">
  <a href="docs/images/demo-kali-desktop.png"><img src="docs/images/demo-kali-desktop.png" alt="同一临时 Kali 会话第9步 CUA 回传的真实桌面截图：Terminal 输出 SANDBOX-PTS DEMO READY" width="78%"></a>
</p>

### 3. 回到 ALKAID 漏洞页，结论/录屏/截图形成闭环

桌面执行结果不是孤立的沙箱录像：ALKAID 漏洞详情的「桌面复现」面板可回放演示录屏、查看已复现结论、耗时/大小、倍速与步骤截图画廊，让“发现漏洞 → 复现成功 → 交付证据”连成一条可审阅链路。

<p align="center">
  <a href="docs/images/demo-alkaid-repro.png"><img src="docs/images/demo-alkaid-repro.png" alt="ALKAID 漏洞详情页的桌面复现面板：录屏回放、已复现、步骤截图（合成 finding + 真实步骤截图合成的演示回放）" width="100%"></a>
</p>

> **ALKAID 画面说明**：使用 ALKAID 内置 `NEXT_PUBLIC_MOCK=1` 合成 finding（虚构的 `demo.internal` 目标）在隔离演示环境渲染，不连接生产 ALKAID。录屏为同一次真实 CUA 步骤截图合成的演示回放，仅用于 README 展示；实际部署使用沙箱内 ffmpeg 的真实录屏。

## 界面预览

> **演示数据声明**：以下截图使用完全合成的演示数据渲染（`rep_demo_*` / `pg-demo-*` / `sha256:demo…` /
> `vision-demo` 等虚构标识），不代表真实客户、目标、运行记录、镜像或模型配置。

**总览：运行状态、复现结果、14 天趋势与服务容量**

<p align="center">
  <a href="docs/images/demo-overview.png"><img src="docs/images/demo-overview.png" alt="Sandbox-PTS 暗色总览（合成演示数据）" width="100%"></a>
</p>

**对话调试：只读桌面检查示例与按会话模型切换**

<p align="center">
  <a href="docs/images/demo-chat-models.png"><img src="docs/images/demo-chat-models.png" alt="Sandbox-PTS 对话调试与模型选择（合成演示数据）" width="100%"></a>
</p>

**模板 / 镜像 / 工具与字典**

<p align="center">
  <a href="docs/images/demo-templates.png"><img src="docs/images/demo-templates.png" alt="Sandbox-PTS 模板与镜像（合成演示数据）" width="49%"></a>
  <a href="docs/images/demo-tools.png"><img src="docs/images/demo-tools.png" alt="Sandbox-PTS 工具与字典（合成演示数据）" width="49%"></a>
</p>

## 与 ALKAID 的关系

- **ALKAID**：自主渗透测试平台，负责目标、任务、漏洞、复现计划、报告与最终交付。
- **Sandbox-PTS**：独立的桌面执行平面，负责沙箱、桌面工具、实时观看、证据回传。
- 从 **ALKAID v0.4.0** 起，主界面包含「沙箱平台」入口，将 `/sandbox-pts/` 同源反代到本服务；
  漏洞详情页的「桌面复现」面板可由 reproducer agent 发起任务，并回写截图/证据到对应发现。

两个仓库独立部署、独立升级；Sandbox-PTS 也可单独用 API Key 运行和调试。

## 快速开始

### 前置条件

- Linux 服务器，Docker Engine + Docker Compose v2。
- 建议 ≥4 核 / 8 GB 内存；真实沙箱镜像较大，磁盘预留 ≥15 GB。
- 可选：已部署的 ALKAID（SSO 与原生「桌面复现」面板需要）。
- `sandbox/cua/fetch-spacesd.sh` 需要能访问 GitHub 发布资源；也可按脚本说明预先放入
  已验证的 `cua-spacesd` 二进制。

### 1. 准备配置

```bash
git clone https://github.com/steveopen1/Sandbox-PTS.git
cd Sandbox-PTS
cp .env.example .env
cp data/templates.example.json data/templates.json
```

编辑 `.env`，至少替换 `GATEWAY_API_KEY`、`INTERNAL_TOKEN`、`VIEW_TOKEN_SECRET`、
`CALLBACK_SECRET`。默认 `DEMO_MODE=0`，`GATEWAY_BIND=127.0.0.1`。

准备挂载：

```bash
mkdir -p /opt/sandbox-pts/tools-store
mkdir -p secrets
# 与 ALKAID 联调：复制同一份 ALKAID 的 jwt.key
cp /path/to/ALKAID/jwt.key secrets/alkaid_jwt.key
# 或仅独立使用 API Key：
# openssl rand -out secrets/alkaid_jwt.key 32
```

`secrets/`、`.env`、运行态数据和 tool 文件均被 `.gitignore` 排除。

### 2. 构建镜像

```bash
# Cua Computer Use 守护进程（glibc desktop 构建）
(cd sandbox/cua && ./fetch-spacesd.sh)

# 轻量 Debian 桌面
docker build -t artex/sandbox-desktop:dev ./sandbox

# Kali 桌面 + web/toolset（可选，体积较大）
docker build -f sandbox/kali/Dockerfile -t artex/sandbox-kali:dev ./sandbox
```

### 3. 构建管理台

```bash
(cd admin-ui && npm ci && npm run build)
mkdir -p web/sandbox-pts
rsync -a admin-ui/dist/ web/sandbox-pts/
```

### 4. 启动

```bash
docker compose up -d --build
curl -s http://127.0.0.1:8080/healthz
```

访问 `http://<server>:8080/sandbox-pts/`，输入 `.env` 的 `GATEWAY_API_KEY`。

镜像构建、Compose 首次启动和 LLM 调用可能需要数分钟；`/healthz` 返回
`ok:true`、`nats_connected:true` 即完成启动。

## 接入 ALKAID

1. 按上方构建并启动 Sandbox-PTS。当前 ALKAID 默认期望复现网关
   `http://127.0.0.1:18080`；本仓库 Compose 默认网关宿主机端口为 `8080`，
   可在 `.env` 设置 `GATEWAY_PORT=18080`，或把 ALKAID 的 `repro.gateway_url`
   改成实际地址。
2. 将 Sandbox-PTS 的 `secrets/alkaid_jwt.key` 与 ALKAID 所在实例的 `jwt.key` 保持同一份。
   重启 Sandbox-PTS 网关后，ALKAID 用户可直接打开同源控制台，无需再次输入 Key。
3. 在 ALKAID 的设置（持久化 settings）中配置复现网关：

| ALKAID settings key | 值 |
| --- | --- |
| `repro.gateway_url` | Sandbox-PTS 网关地址，例如 `http://127.0.0.1:18080` |
| `repro.api_key` | Sandbox-PTS `.env` 的 `GATEWAY_API_KEY` |
| `repro.admin_key` | 建议填 `ADMIN_API_KEY`；未单独设置时回退 `repro.api_key` |
| `repro.callback_secret` | Sandbox-PTS `.env` 的 `CALLBACK_SECRET` |
| `repro.write_evidence` | `1`/`true` 时将复现截图回写为 ALKAID 漏洞原生证据（可选） |

4. ALKAID v0.4.0+ 的导航「沙箱平台」打开 `/sandbox-pts/`；漏洞详情的
   「桌面复现」面板可查看实时桌面、录制回放和复现步骤。

管理台写操作需要 `.env` 中的 `ADMIN_API_KEY`（若未设置则回退 `GATEWAY_API_KEY`）。

## 模型配置

单模型：

```dotenv
LLM_BASE_URL=https://your-openai-compatible-host/v1
LLM_API_KEY=...
LLM_MODEL=your-model
```

多模型切换（管理台对话「⚡ 模型」菜单）：

```bash
python3 - <<'PY'
import base64, json
profiles = [
  {"id":"default-provider","name":"default-provider","format":"openai",
   "base_url":"https://provider-a/v1","api_key":"...","model":"model-a","is_default":True},
  {"id":"fast","name":"fast","format":"openai","base_url":"https://provider-b/v1","api_key":"...","model":"model-b"},
]
print(base64.b64encode(json.dumps(profiles).encode()).decode())
PY
```

把输出粘贴到 `.env` 的单行 `LLM_PROFILES_B64=`。每个 profile 可独立设置
`base_url`、`api_key`、`model`、`session_header_key`；不设置时回退单个 `LLM_*` 配置。
模型密钥只在服务端使用，模型目录 API 仅返回 id/name/format/model/default。

## 接口与契约

- `GET /healthz`：服务状态（不含任何密钥）。
- `POST /api/v1/vulns`：提交 `artex.vuln.found/v1` 事件，返回 `run_id`。
- `GET /api/v1/runs[/{id}]`：运行列表、步骤和结果。
- `GET /api/admin/overview`：管理台概览。
- `POST /api/admin/playground/sessions`：新建隔离桌面会话。
- `PATCH /api/admin/playground/sessions/{sid}/model`：按会话切换模型。
- `contracts/*.schema.json`：事件与结果 Schema；`contracts/examples/`：示例载荷。
- 回调请求头 `X-Artex-Signature: sha256=HMAC_SHA256(CALLBACK_SECRET, "<timestamp>."+raw_body)`。

事件中的 `repro_hint.candidate_steps` 可用于确定性演示；不提供时由
`PLANNER` / ComputerAgent 按模型规划执行。

## 配置速查

| 项目 | 位置 / 环境变量 |
| --- | --- |
| 网关与 Key | `.env`：`GATEWAY_API_KEY`、`ADMIN_API_KEY`、`GATEWAY_BIND/PORT` |
| ALKAID SSO | `ALKAID_JWT_KEY_HOST_FILE` → `secrets/alkaid_jwt.key` |
| 沙箱模板 | `data/templates.json`（从 `data/templates.example.json` 复制），Compose 挂载 `./data:/data` |
| 沙箱镜像 | `.env`：`SANDBOX_IMAGE_MAP`、`SANDBOX_ALLOWED_IMAGES` |
| 手动工具与字典 | 宿主机 `SANDBOX_TOOLS_DIR` 只读挂载到每个沙箱 `/opt/tools` |
| 并发与保温 | `SANDBOX_MAX_ACTIVE`、`SANDBOX_POOL_SIZE`、`PLAYGROUND_TTL_S` |
| 模型 | `LLM_*` 或 `LLM_PROFILES_B64` |
| Demo | `DEMO_MODE=0` 默认关闭；仅演示环境显式开启 |

## 目录

```text
admin-ui/       React + Vite 管理台（ALKAID 风格主题/ Lucide 图标）
services/
  gateway/      运行、会话、模型目录、控制台静态资源、回调
  sandbox_service/  Docker 沙箱生命周期、模板、工具上传
  report_agent/  ComputerAgent / LLM / 工具清单 / 录屏 / 证据
  common/        配置、NATS、签名
  patches/       运行镜像内的 CUA 兼容补丁
sandbox/        Debian/Kali 桌面镜像、CUA daemon、noVNC、录屏
contracts/      vuln.found / repro.completed JSON Schema 与示例
data/           templates.example.json；运行态 JSON 不入库
tools/          smoke_test.py
web/            管理台构建产物目录（dist 不入库）
```

## 数据与安全

- 客户部署保持 `DEMO_MODE=0`；不要暴露默认/示例 Key。
- `.env`、`jwt.key`、数据库、证据、工具上传、`data/sandboxes.json` 不应提交或发布。
- 管理台/网关挂载 Docker socket，等价于宿主机 root 权限；当前面向单租户/受信管理员，
  不要在不可信网络中直接暴露 Docker API 或多租户共用。
- 沙箱默认在 `internal` 网络；需要联网的对话/复现应通过显式 egress 策略控制。
- 生产请放在 TLS 反向代理后，限制管理台入口，并备份 `artex-data` / `artex-evidence` 卷。
- 日志、截图和录屏可能包含敏感数据；按组织保留/删除策略处理。

## 许可与致谢

- 本仓库采用 [AGPL-3.0](LICENSE)，与配套的 ALKAID 一致。
- Computer Use 层使用 [Cua](https://github.com/trycua/cua) / `cua-sandbox` 与 `cua-spacesd`；
  CUA 二进制按 `sandbox/cua/fetch-spacesd.sh` 单独获取，不随源码提交。
- 前端使用 React、Ant Design、Lucide 等各自许可的开源组件；镜像中的 Debian/Kali 与工具遵循各自许可。
- 仅限合法授权测试；使用本项目即表示你已获得对目标的书面授权并对全部操作负责。
