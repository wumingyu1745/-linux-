"""
企业微信通知模块 —— 通过应用 API 给管理员发消息
"""
import json
import requests
import os
import time

CONFIG_PATH = os.path.join(os.path.dirname(__file__), 'config.json')

_access_token = None
_access_token_expires = 0


def _get_access_token():
    """获取企业微信 access_token，缓存复用"""
    global _access_token, _access_token_expires
    now = time.time()
    if _access_token and now < _access_token_expires - 300:
        return _access_token
    cfg = _load_config()
    app = cfg.get('wecom_app', {})
    try:
        resp = requests.get(
            'https://qyapi.weixin.qq.com/cgi-bin/gettoken',
            params={'corpid': app['corp_id'], 'corpsecret': app['secret']},
            timeout=10
        ).json()
        _access_token = resp['access_token']
        _access_token_expires = now + resp.get('expires_in', 7200)
        return _access_token
    except Exception:
        return None


def _load_config():
    with open(CONFIG_PATH, 'r') as f:
        return json.load(f)


def _send(text):
    """通过应用 API 给管理员发消息"""
    cfg = _load_config()
    if not cfg.get('enabled'):
        return False

    token = _get_access_token()
    if not token:
        return False

    app = cfg.get('wecom_app', {})
    admin_user = app.get('admin_user', 'WuMingYu')
    agent_id = app.get('agent_id', 1000002)

    try:
        resp = requests.post(
            'https://qyapi.weixin.qq.com/cgi-bin/message/send',
            params={'access_token': token},
            json={
                'touser': admin_user,
                'msgtype': 'text',
                'agentid': agent_id,
                'text': {'content': text}
            },
            timeout=10
        ).json()
        return resp.get('errcode') == 0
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
    _send(
        f'[借用申请]\n'
        f'{student_name}({student_id}) 申请借用「{tool_name}」{hint}\n'
        f'预计归还：{expected_return}\n'
        f'回复"同意"通过，"拒绝"驳回'
    )


def borrow_approved_notify(tool_name, student_name, student_id, borrower_qq):
    if not _is_event_on('borrow_approved'):
        return
    _send(f'[借用已通过]\n{student_name}({student_id}) 借用「{tool_name}」已通过审核')


def borrow_rejected_notify(tool_name, student_name, student_id, borrower_qq, reason=''):
    if not _is_event_on('borrow_rejected'):
        return
    extra = f'\n原因：{reason}' if reason else ''
    _send(f'[借用被拒绝]\n{student_name}({student_id}) 借用「{tool_name}」被拒绝{extra}')


def return_request_notify(records):
    if not _is_event_on('return_request'):
        return
    if len(records) == 1:
        t, n, sid = records[0]
        _send(f'[归还申请]\n{n}({sid}) 提交归还「{t}」\n回复"通过还"通过，"拒绝还"驳回')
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
