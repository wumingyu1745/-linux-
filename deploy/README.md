# 部署说明

本目录包含将实验室工具借还系统部署到 Linux 边缘设备所需的配置文件。

## 文件说明

| 文件 | 用途 |
|------|------|
| `lab-tool.service` | systemd 服务文件，实现 Flask 应用开机自启动 |
| `kiosk.desktop` | 桌面自动启动文件，实现浏览器开机全屏打开系统 |
| `install.sh` | 一键部署脚本 |

## 一键部署

```bash
cd ~/桌面/lab_tool_system/deploy
bash install.sh
```

## 手动部署

### 1. 安装 systemd 服务

```bash
# 复制服务文件
sudo cp lab-tool.service /etc/systemd/system/

# 重载配置
sudo systemctl daemon-reload

# 启用开机自启
sudo systemctl enable lab-tool

# 立即启动
sudo systemctl start lab-tool

# 查看运行状态
sudo systemctl status lab-tool
```

### 2. 配置浏览器 Kiosk 模式

```bash
mkdir -p ~/.config/autostart
cp kiosk.desktop ~/.config/autostart/lab-kiosk.desktop
```

## 常用管理命令

```bash
# 查看服务状态
sudo systemctl status lab-tool

# 重启服务（代码修改后）
sudo systemctl restart lab-tool

# 停止服务
sudo systemctl stop lab-tool

# 查看实时日志
sudo journalctl -u lab-tool -f
```

---

## QQ 通知部署（NapCat）

本系统使用 NapCat 通过 QQ 群发送实时通知（借出、归还、超期等）。

### 一键部署 NapCat

```bash
cd ~/桌面/qq_sys/deploy
bash setup-napcat.sh
```

### 配置步骤

1. 部署完成后，浏览器打开 `http://<本机IP>:6099` 扫码登录 QQ（建议用专用小号）
2. 登录后访问 `http://<本机IP>:5000/admin/qq-groups` 获取目标群号
3. 编辑项目根目录的 `config.json`：
   ```json
   {
       "napcat_url": "http://localhost:3000",
       "group_id": 123456789,    // 填入你的 QQ 群号
       "enabled": true,           // 改为 true 启用通知
       ...
   }
   ```
4. 重启 Flask 应用使配置生效

### 日常管理

```bash
# 查看 NapCat 日志
docker compose -f ~/桌面/qq_sys/deploy/docker-compose.yml logs -f napcat

# 重启 NapCat
docker compose -f ~/桌面/qq_sys/deploy/docker-compose.yml restart napcat

# 停止 NapCat
docker compose -f ~/桌面/qq_sys/deploy/docker-compose.yml stop
```
