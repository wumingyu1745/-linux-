"""
企业微信通知模块 —— 通过群机器人 Webhook 发送消息
"""
import json
import requests
import os

CONFIG_PATH = os.path.join(os.path.dirname(__file__), 'config.json')


def _load_config():
    with open(CONFIG_PATH, 'r') as f:
        return json.load(f)


def _send(text):
    """发送群机器人消息"""
    cfg = _load_config()
    if not cfg.get('enabled'):
        return False

    url = cfg.get('wecom_webhook', '')
    if not url:
        return False

    try:
        resp = requests.post(url, json={
            'msgtype': 'text',
            'text': {'content': text}
        }, timeout=10)
        data = resp.json()
        return data.get('errcode') == 0
    except Exception:
        return False


def _is_event_on(name):
    cfg = _load_config()
    return cfg.get('events', {}).get(name, True)


# ============================================================
# 对外接口
# ============================================================

def borrow_request_notify(tool_name, student_name, student_id, count, expected_return):
    if not _is_event_on('new_borrow_request'):
        return
    hint = f' ×{count}' if count > 1 else ''
    msg = (
        f'[借用申请]\n'
        f'{student_name}({student_id}) 申请借用「{tool_name}」{hint}\n'
        f'预计归还：{expected_return}\n'
        f'请管理员审核'
    )
    site = _load_config().get('site_url', '')
    if site:
        msg += f'\n\n👉 审核入口：{site}/admin/login'
    _send(msg)


def borrow_approved_notify(tool_name, student_name, student_id, borrower_qq):
    if not _is_event_on('borrow_approved'):
        return
    _send(
        f'[借用已通过]\n'
        f'{student_name}({student_id}) 借用「{tool_name}」已通过审核\n'
        f'借用人QQ：{borrower_qq}'
    )


def borrow_rejected_notify(tool_name, student_name, student_id, borrower_qq, reason=''):
    if not _is_event_on('borrow_rejected'):
        return
    extra = f'\n原因：{reason}' if reason else ''
    _send(
        f'[借用被拒绝]\n'
        f'{student_name}({student_id}) 借用「{tool_name}」被拒绝{extra}\n'
        f'借用人QQ：{borrower_qq}'
    )


def return_request_notify(records):
    if not _is_event_on('return_request'):
        return
    if len(records) == 1:
        t, n, sid = records[0]
        _send(f'[归还申请]\n{n}({sid}) 提交归还「{t}」，等待审核')
    else:
        lines = [f'  {n}({sid}) → {t}' for t, n, sid in records]
        _send(f'[归还申请]\n以下 {len(records)} 件工具已提交归还：\n' + '\n'.join(lines))


def return_approved_notify(tool_name, student_name, student_id):
    if not _is_event_on('return_approved'):
        return
    _send(f'[归还已通过]\n管理员已通过 {student_name}({student_id}) 的归还：「{tool_name}」已恢复可借')


def return_rejected_notify(tool_name, student_name, student_id, reason):
    if not _is_event_on('return_rejected'):
        return
    extra = f'\n原因：{reason}' if reason else ''
    _send(f'[归还被拒绝]\n管理员拒绝了 {student_name}({student_id}) 的归还：「{tool_name}」{extra}')


def overdue_notify(overdue_list):
    if not _is_event_on('overdue_reminder'):
        return
    if not overdue_list:
        return
    lines = []
    for item in overdue_list:
        lines.append(
            f'  「{item["tool_name"]}」{item["student_name"]}({item["student_id"]}) '
            f'预计归还：{item["expected_return"]}  '
            f'电话：{item["phone"]}  QQ：{item["qq"]}'
        )
    _send(f'[超期提醒]\n以下 {len(overdue_list)} 件工具已超期未还：\n' + '\n'.join(lines))
