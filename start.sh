#!/usr/bin/env bash
# macOS / Linux 启动脚本：建独立虚拟环境、装依赖、起服务
set -e
cd "$(dirname "$0")"

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "[!] 没找到 python3，请先安装 Python 3.9+"
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "[1/3] 创建虚拟环境（不会影响系统 Python）..."
  "$PY" -m venv .venv
fi

VENV=".venv/bin/python"
if ! "$VENV" -c "import flask, requests, playwright" >/dev/null 2>&1; then
  echo "[2/3] 安装依赖（只有第一次）..."
  "$VENV" -m pip install -r requirements.txt
fi

echo "[3/3] 启动服务： http://127.0.0.1:5151"
exec "$VENV" app.py --open
