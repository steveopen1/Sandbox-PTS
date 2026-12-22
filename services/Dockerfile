FROM python:3.12-slim

# Pip mirrors for fast/reliable builds from CN networks (override with --build-arg).
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ARG TORCH_INDEX_URL=https://mirror.sjtu.edu.cn/pytorch-wheels/cpu/

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DEFAULT_TIMEOUT=120

COPY requirements.txt .
RUN pip install --no-cache-dir -i "$PIP_INDEX_URL" -r requirements.txt

# CPU-only torch/torchvision: qwen_vl_utils (imported by cua-agent's generic_vlm loop for
# smart_resize) does `import torch` at module import.
RUN pip install --no-cache-dir -i "$TORCH_INDEX_URL" --extra-index-url "$PIP_INDEX_URL" torch torchvision

# cua-agent's catch-all generic_vlm loop never passes native `tools`; patch so tool-calling
# models (e.g. deepseek-v4.1-flash) answer with structured tool_calls instead of DSML text.
COPY patches/patch_cua_agent_generic_vlm.py /tmp/patch_cua_agent_generic_vlm.py
RUN python /tmp/patch_cua_agent_generic_vlm.py

COPY . .

# gateway / sandbox-service / report-agent all run from this image:
#   uvicorn gateway.app:app --host 0.0.0.0 --port 8080
#   uvicorn sandbox_service.app:app --host 0.0.0.0 --port 8090
#   python -m report_agent.worker
