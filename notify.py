"""
QQ 群通知模块 —— 通过 NapCat (OneBot v11) HTTP API 发送群消息
NapCat 运行在本地 Docker 容器中，无需官方机器人审核
"""
import json
import requests
import os

CONFIG_PATH = os.path.join(os.path.dirname(__file__), 'config.json')


def _load_config():
    with open(CONFIG_PATH, 'r') as f:
        return json.load(f)


def _api_url(path):
    cfg = _load_config()
    base = cfg.get('napcat_url', 'http://localhost:3000')
    return f'{base.rstrip("/")}/{path.lstrip("/")}'


def _api_headers():
    cfg = _load_config()
    headers = {}
    token = cfg.get('napcat_token', '')
    if token:
        headers['Authorization'] = f'Bearer {token}'
    return headers


def list_groups():
    """获取机器人加入的所有群聊（返回 QQ 群号和群名）"""
    try:
        resp = requests.get(_api_url('/get_group_list'), headers=_api_headers(), timeout=10)
        data = resp.json()
        if data.get('status') == 'ok':
            return data.get('data', [])
        return []
    except Exception:
        return []


def _send(text, target_id=None):
    """发送私聊消息，target_id 为空则使用 config 中的 user_id"""
    cfg = _load_config()
    if not cfg.get('enabled'):
        return False

    user_id = str(target_id) if target_id else str(cfg.get('user_id', ''))
    if not user_id or user_id == 'None':
        return False

    try:
        resp = requests.post(
            _api_url('/send_private_msg'),
            headers=_api_headers(),
            json={'user_id': user_id, 'message': text},
            timeout=10
        )
        data = resp.json()
        if data.get('status') != 'ok':
            with open('/tmp/notify_error.log', 'a') as f:
                f.write(f'[send_fail] user_id={user_id} resp={data}\n')
        return data.get('status') == 'ok'
    except Exception as e:
        with open('/tmp/notify_error.log', 'a') as f:
            f.write(f'[send_exception] user_id={user_id} error={e}\n')
        return False


def _is_event_on(name):
    cfg = _load_config()
    return cfg.get('events', {}).get(name, True)


# ============================================================
# 对外接口
# ============================================================

def borrow_notify(tool_name, student_name, student_id, count, expected_return):
    if not _is_event_on('new_borrow'):
        return
    hint = f' ×{count}' if count > 1 else ''
    _send(
        f'[工具借出]\n'
        f'{student_name}({student_id}) 借用了「{tool_name}」{hint}\n'
        f'预计归还：{expected_return}'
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


# ============================================================
# 借用审核相关
# ============================================================

def borrow_request_notify(tool_name, student_name, student_id, count, expected_return):
    """通知管理员有借用申请（发到 config 中的 user_id）"""
    if not _is_event_on('new_borrow_request'):
        return
    hint = f' ×{count}' if count > 1 else ''
    _send(
        f'[借用申请]\n'
        f'{student_name}({student_id}) 申请借用「{tool_name}」{hint}\n'
        f'预计归还：{expected_return}\n'
        f'请管理员审核'
    )


def borrow_approved_notify(tool_name, student_name, student_id, borrower_qq):
    """通知管理员借用已通过"""
    if not _is_event_on('borrow_approved'):
        return
    _send(
        f'[借用已通过]\n'
        f'{student_name}({student_id}) 借用「{tool_name}」已通过审核\n'
        f'借用人QQ：{borrower_qq}'
    )


def borrow_rejected_notify(tool_name, student_name, student_id, borrower_qq, reason=''):
    """通知管理员借用被拒绝"""
    if not _is_event_on('borrow_rejected'):
        return
    extra = f'\n原因：{reason}' if reason else ''
    _send(
        f'[借用被拒绝]\n'
        f'{student_name}({student_id}) 借用「{tool_name}」被拒绝{extra}\n'
        f'借用人QQ：{borrower_qq}'
    )
