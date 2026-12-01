"""
GPIO 桥接脚本 —— 轮询云服务器开锁队列，触发本地 GPIO
"""
import subprocess
import json
import time
import urllib.request
import os

CLOUD_URL = 'http://106.55.20.69:5000'
CONFIG_PATH = os.path.join(os.path.dirname(__file__), 'config.json')


def load_config():
    with open(CONFIG_PATH, 'r') as f:
        return json.load(f)


def trigger_gpio(location):
    """触发本地 GPIO 开锁"""
    cfg = load_config()
    pin = cfg.get('gpio_pins', {}).get(location)
    common = cfg.get('gpio_common')
    duration = cfg.get('unlock_duration', 0.4)
    if not pin:
        print(f"[GPIO] 位置 {location} 无引脚映射，跳过")
        return

    idle = 0 if cfg.get('active_low', False) else 0
    pulse = 1 if not cfg.get('active_low', False) else 0

    cmd = f'gpio write {pin} {idle}'
    if common:
        cmd += f'; gpio write {common} {idle}'
    subprocess.run(cmd, shell=True, capture_output=True)

    time.sleep(0.01)

    cmd = f'gpio write {pin} {pulse}'
    if common:
        cmd += f'; gpio write {common} {pulse}'
    subprocess.run(cmd, shell=True, capture_output=True)

    time.sleep(duration)

    cmd = f'gpio write {pin} {idle}'
    if common:
        cmd += f'; gpio write {common} {idle}'
    subprocess.run(cmd, shell=True, capture_output=True)
    print(f"[GPIO] 开锁完成: {location} (wPi{pin})")


def mark_done(unlock_id):
    """通知云服务器开锁完成"""
    try:
        req = urllib.request.Request(
            f'{CLOUD_URL}/api/unlock-done/{unlock_id}',
            method='POST'
        )
        urllib.request.urlopen(req, timeout=5)
    except Exception as e:
        print(f"[API] 标记完成失败: {e}")


def main():
    print("[Bridge] GPIO 桥接启动，轮询云服务器...")
    print(f"[Bridge] 云服务器: {CLOUD_URL}")

    # 初始化所有引脚为输出模式并拉低
    cfg = load_config()
    pins = set(cfg.get('gpio_pins', {}).values())
    common = cfg.get('gpio_common')
    if common is not None:
        pins.add(common)
    for pin in pins:
        subprocess.run(f'gpio mode {pin} out', shell=True, capture_output=True)
        subprocess.run(f'gpio write {pin} 0', shell=True, capture_output=True)
    print(f"[Bridge] 引脚已初始化: {sorted(pins)}")

    while True:
        try:
            resp = urllib.request.urlopen(f'{CLOUD_URL}/api/pending-unlocks', timeout=5)
            data = json.loads(resp.read())
            for item in data:
                print(f"[Bridge] 执行开锁: {item['tool_name']} → {item['location']}")
                trigger_gpio(item['location'])
                mark_done(item['id'])
        except Exception as e:
            print(f"[Bridge] 轮询异常: {e}")
        time.sleep(2)


if __name__ == '__main__':
    main()
