#!/bin/bash
# =====================================================
# 实验室工具借还登记系统 - Linux 部署脚本
# 功能：
#   1. 安装 systemd 服务 → 开机自启动 Flask 应用
#   2. 配置浏览器 Kiosk 模式 → 开机全屏打开系统
# =====================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

echo "========================================"
echo "  实验室工具借还系统 - 部署脚本"
echo "========================================"
echo "项目目录: $PROJECT_DIR"
echo ""

# --- 步骤 1：安装 systemd 服务 ---
echo "[1/3] 安装 systemd 服务..."

SERVICE_FILE="/etc/systemd/system/lab-tool.service"

# 生成服务文件（替换为用户实际路径）
sudo tee "$SERVICE_FILE" > /dev/null << EOF
[Unit]
Description=实验室工具借还登记系统 Web 服务
After=network.target

[Service]
Type=simple
User=$USER
WorkingDirectory=$PROJECT_DIR
ExecStart=/usr/bin/python3 $PROJECT_DIR/app.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable lab-tool.service
sudo systemctl start lab-tool.service

echo "  ✓ systemd 服务已安装并启动"
echo "  查看状态: sudo systemctl status lab-tool"
echo "  查看日志: sudo journalctl -u lab-tool -f"
echo ""

# --- 步骤 2：配置浏览器自动启动 ---
echo "[2/3] 配置浏览器 Kiosk 模式..."

AUTOSTART_DIR="$HOME/.config/autostart"
mkdir -p "$AUTOSTART_DIR"

cat > "$AUTOSTART_DIR/lab-kiosk.desktop" << EOF
[Desktop Entry]
Type=Application
Name=LabToolKiosk
Comment=实验室工具借还登记终端 - 触摸屏全屏模式
Exec=chromium-browser --kiosk --incognito --disable-infobars --no-first-run --disable-session-crashed-bubble http://localhost:5000
X-GNOME-Autostart-enabled=true
EOF

echo "  ✓ 浏览器 Kiosk 配置已创建"
echo "  文件位置: $AUTOSTART_DIR/lab-kiosk.desktop"
echo ""

# --- 步骤 3：检查网络配置 ---
echo "[3/3] 网络访问信息..."
IP_ADDR=$(hostname -I 2>/dev/null | awk '{print $1}')
echo "  本地访问:  http://localhost:5000"
echo "  局域网访问: http://$IP_ADDR:5000"
echo ""

# --- 完成 ---
echo "========================================"
echo "  部署完成！"
echo "========================================"
echo ""
echo "系统将在下次重启后自动运行。"
echo "如需立即生效而不重启，请执行："
echo "  sudo systemctl restart lab-tool"
echo ""
echo "触摸屏浏览器将在下次登录桌面后自动全屏打开。"
echo "如需立即测试浏览器 Kiosk 模式："
echo "  chromium-browser --kiosk http://localhost:5000 &"
