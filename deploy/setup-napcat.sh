#!/bin/bash
# ============================================================
# NapCat QQ 机器人一键部署脚本 (Linux)
# ============================================================
set -e

echo "=== NapCat QQ 机器人部署 ==="
echo ""

# 检查 Docker
if ! command -v docker &>/dev/null; then
    echo "[错误] 未安装 Docker，请先安装: curl -fsSL https://get.docker.com | sh"
    exit 1
fi

# 检查 docker compose
if docker compose version &>/dev/null; then
    COMPOSE="docker compose"
elif docker-compose version &>/dev/null; then
    COMPOSE="docker-compose"
else
    echo "[错误] 未找到 docker compose"
    exit 1
fi

cd "$(dirname "$0")"

echo "[1/3] 拉取 NapCat 镜像..."
docker pull napcat/napcat:latest

echo "[2/3] 启动 NapCat 容器..."
$COMPOSE up -d

echo "[3/3] 等待 NapCat 启动..."
sleep 5

# 检测本机 IP
IP=$(hostname -I 2>/dev/null | awk '{print $1}')
if [ -z "$IP" ]; then
    IP="localhost"
fi

echo ""
echo "============================================"
echo "  NapCat 部署完成！"
echo "============================================"
echo ""
echo "  接下来请按以下步骤操作："
echo ""
echo "  1. 浏览器打开: http://${IP}:6099"
echo "  2. 使用一个 QQ 号扫码登录（建议用专用小号）"
echo "  3. 登录后，浏览器打开: http://${IP}:5000/admin/qq-groups"
echo "     查看机器人加入的群聊，获取目标群的 QQ 群号"
echo "  4. 编辑 config.json，填入 group_id 并设置 enabled: true"
echo ""
echo "  API 地址: http://localhost:3000"
echo "  Web 管理: http://${IP}:6099"
echo ""
echo "  查看日志: $COMPOSE logs -f napcat"
echo "  停止服务: $COMPOSE stop"
echo "============================================"
