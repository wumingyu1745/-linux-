"""
GPIO 控制模块 —— 通过 WiringPi gpio 命令控制柜锁
每个柜锁需要 Dx(选择线) + D(公共使能线) 同时动作
无 GPIO 硬件的环境自动跳过
"""
import subprocess
import threading
import json
import os
import time

CONFIG_PATH = os.path.join(os.path.dirname(__file__), 'config.json')

_pin_states = {}

# 检测 gpio 命令是否可用
_available = False
try:
    subprocess.run('gpio -v', shell=True, capture_output=True, check=True)
    _available = True
except Exception:
    pass


def _load_config():
    with open(CONFIG_PATH, 'r') as f:
        return json.load(f)


def _run(cmd):
    if not _available:
        return
    try:
        subprocess.run(cmd, shell=True, capture_output=True, check=True)
    except subprocess.CalledProcessError:
        pass


def init_pin(pin, active_low=False):
    """初始化引脚为输出模式"""
    _run(f'gpio mode {pin} out')
    level = 1 if active_low else 0
    _run(f'gpio write {pin} {level}')
    _pin_states[pin] = level


def init_all_pins():
    """初始化配置中所有引脚"""
    if not _available:
        print("GPIO 不可用（非 Orange Pi 环境），跳过初始化")
        return
    try:
        cfg = _load_config()
    except Exception:
        return
    active_low = cfg.get('active_low', False)
    pins = set(cfg.get('gpio_pins', {}).values())
    common = cfg.get('gpio_common')
    if common is not None:
        pins.add(common)
    for pin in pins:
        init_pin(pin, active_low)
    mode = "低电平触发" if active_low else "高电平触发"
    print(f"GPIO 初始化完成: {sorted(pins)} 公共使能:wPi{common} {mode}")


def _write_pins(pin, common_pin, value):
    """同时写 Dx 和 D（合并为一条 shell 命令，减少延迟）"""
    if common_pin is not None:
        _run(f'gpio write {common_pin} {value}; gpio write {pin} {value}')
        _pin_states[common_pin] = value
    else:
        _run(f'gpio write {pin} {value}')
    _pin_states[pin] = value


def unlock(pin, common_pin=None, duration=None):
    """开锁（在线程中执行）"""
    if not _available:
        return
    try:
        cfg = _load_config()
    except Exception:
        cfg = {}
    active_low = cfg.get('active_low', False)
    if duration is None:
        duration = cfg.get('unlock_duration', 0.4)
    if common_pin is None:
        common_pin = cfg.get('gpio_common')

    idle  = 1 if active_low else 0
    pulse = 0 if active_low else 1

    def _do_unlock():
        # 确保空闲
        _write_pins(pin, common_pin, idle)
        time.sleep(0.01)
        # 同时拉高开锁
        _write_pins(pin, common_pin, pulse)
        time.sleep(duration)
        # 同时拉低
        _write_pins(pin, common_pin, idle)

    t = threading.Thread(target=_do_unlock, daemon=True)
    t.start()


def unlock_by_location(location, duration=None):
    """根据位置名称触发对应 GPIO 开锁"""
    try:
        cfg = _load_config()
    except Exception:
        return False
    pins = cfg.get('gpio_pins', {})
    pin = pins.get(location)
    if pin is not None:
        unlock(pin, cfg.get('gpio_common'), duration)
        return True
    return False
