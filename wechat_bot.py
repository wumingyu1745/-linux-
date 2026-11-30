"""
企业微信双向通信模块
处理企业微信应用回调消息，实现指令操作
"""
import json
import sqlite3
import time
import os
import requests
from datetime import datetime

DATABASE = os.path.join(os.path.dirname(__file__), 'lab_tools.db')
CONFIG_PATH = os.path.join(os.path.dirname(__file__), 'config.json')

# 企业微信应用凭证
CORPID = 'wwc50061ef55de313c'
SECRET = 'x-v0KUsTXaSxJDsMofraOwt7_USFRwpJrMagwWMXID0'
AGENTID = 1000002

_access_token = None
_access_token_expires = 0


def _load_config():
    with open(CONFIG_PATH, 'r') as f:
        return json.load(f)


def _get_db():
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    return db


def get_access_token():
    """获取企业微信 access_token，缓存复用"""
    global _access_token, _access_token_expires
    now = time.time()
    if _access_token and now < _access_token_expires - 300:
        return _access_token
    try:
        resp = requests.get(
            'https://qyapi.weixin.qq.com/cgi-bin/gettoken',
            params={'corpid': CORPID, 'corpsecret': SECRET},
            timeout=10
        ).json()
        _access_token = resp['access_token']
        _access_token_expires = now + resp.get('expires_in', 7200)
        return _access_token
    except Exception as e:
        print(f'[wechat] 获取 token 失败: {e}')
        return None


def send_text(user, content):
    """通过应用 API 给指定用户发文本消息"""
    token = get_access_token()
    if not token:
        return False
    try:
        resp = requests.post(
            f'https://qyapi.weixin.qq.com/cgi-bin/message/send',
            params={'access_token': token},
            json={
                'touser': user,
                'msgtype': 'text',
                'agentid': AGENTID,
                'text': {'content': content}
            },
            timeout=10
        ).json()
        if resp.get('errcode') == 0:
            return True
        print(f'[wechat] 发送失败: {resp}')
        return False
    except Exception as e:
        print(f'[wechat] 发送异常: {e}')
        return False


def _find_pending_borrows(db):
    return db.execute('''
        SELECT br.*, t.name AS tool_name
        FROM borrow_record br
        JOIN tool t ON br.tool_id = t.id
        WHERE br.status = 'pending_borrow'
        ORDER BY br.borrow_time DESC
    ''').fetchall()


def _find_pending_returns(db):
    return db.execute('''
        SELECT br.*, t.name AS tool_name
        FROM borrow_record br
        JOIN tool t ON br.tool_id = t.id
        WHERE br.status = 'pending'
        ORDER BY br.borrow_time DESC
    ''').fetchall()


def _approve_borrow(db, record_id):
    rec = db.execute(
        "SELECT * FROM borrow_record WHERE id=? AND status='pending_borrow'", (record_id,)
    ).fetchone()
    if not rec:
        return None
    db.execute("UPDATE borrow_record SET status='borrowed' WHERE id=?", (record_id,))
    borrowed_total = db.execute(
        "SELECT COALESCE(SUM(borrow_count),0) FROM borrow_record WHERE tool_id=? AND status IN ('borrowed','pending','pending_borrow')",
        (rec['tool_id'],)
    ).fetchone()[0]
    tool = db.execute("SELECT quantity FROM tool WHERE id=?", (rec['tool_id'],)).fetchone()
    if tool and borrowed_total >= tool['quantity']:
        db.execute("UPDATE tool SET status='已借出' WHERE id=?", (rec['tool_id'],))
    # 加入开锁队列
    tool_info = db.execute("SELECT name, location FROM tool WHERE id=?", (rec['tool_id'],)).fetchone()
    if tool_info and tool_info['location']:
        db.execute(
            "INSERT INTO unlock_queue (tool_id, location, created_at) VALUES (?, ?, ?)",
            (rec['tool_id'], tool_info['location'], datetime.now().strftime('%Y-%m-%dT%H:%M'))
        )
    db.commit()
    return rec, tool_info['name'] if tool_info else '未知'


def _reject_borrow(db, record_id):
    rec = db.execute(
        "SELECT * FROM borrow_record WHERE id=? AND status='pending_borrow'", (record_id,)
    ).fetchone()
    if not rec:
        return None
    db.execute("DELETE FROM borrow_record WHERE id=?", (record_id,))
    db.commit()
    return rec


def _approve_return(db, record_id):
    rec = db.execute(
        "SELECT * FROM borrow_record WHERE id=? AND status='pending'", (record_id,)
    ).fetchone()
    if not rec:
        return None
    actual_return = datetime.now().strftime('%Y-%m-%dT%H:%M')
    db.execute("UPDATE borrow_record SET actual_return=?, status='returned' WHERE id=?", (actual_return, record_id))
    borrowed_total = db.execute(
        "SELECT COALESCE(SUM(borrow_count),0) FROM borrow_record WHERE tool_id=? AND status IN ('borrowed','pending','pending_borrow')",
        (rec['tool_id'],)
    ).fetchone()[0]
    tool = db.execute("SELECT quantity FROM tool WHERE id=?", (rec['tool_id'],)).fetchone()
    if tool and borrowed_total < tool['quantity']:
        db.execute("UPDATE tool SET status='可借' WHERE id=?", (rec['tool_id'],))
    db.commit()
    return rec


def _reject_return(db, record_id, reason=''):
    rec = db.execute(
        "SELECT * FROM borrow_record WHERE id=? AND status='pending'", (record_id,)
    ).fetchone()
    if not rec:
        return None
    note = '审核不通过'
    if reason:
        note += f'：{reason}'
    db.execute("UPDATE borrow_record SET status='borrowed', note=? WHERE id=?", (note, record_id))
    db.commit()
    return rec


def process_message(msg_content, user_id):
    """处理收到的文本消息，返回回复内容"""
    msg = msg_content.strip()
    msg_lower = msg.lower()
    db = _get_db()

    # === 帮助 ===
    if msg_lower in ('帮助', 'help', 'h', '?'):
        db.close()
        return (
            '📋 **可用指令**：\n'
            '  **同意** / **通过** — 通过最新一条借用申请\n'
            '  **拒绝** [原因] — 拒绝最新一条借用申请\n'
            '  **列表** — 查看待审核（借用+归还）\n'
            '  **还** [学号] — 查询某人未归还记录\n'
            '  **通过还** — 通过最新一条归还申请\n'
            '  **拒绝还** [原因] — 拒绝最新一条归还申请\n'
            '  **添加工具** 名称 类别 位置 [数量] — 添加工具\n'
            '  **帮助** — 显示此帮助'
        )

    # === 待审核列表 ===
    if msg_lower in ('列表', '待审核', 'list', '查看'):
        borrows = _find_pending_borrows(db)
        returns = _find_pending_returns(db)
        if not borrows and not returns:
            db.close()
            return '当前没有待审核的申请'
        lines = []
        if borrows:
            lines.append(f'📥 **待审核借用**（{len(borrows)} 条）：')
            for r in borrows:
                lines.append(f'  #{r["id"]} {r["name"]}({r["student_id"]}) → {r["tool_name"]} 预计归还：{r["expected_return"]}')
        if returns:
            lines.append(f'📤 **待审核归还**（{len(returns)} 条）：')
            for r in returns:
                lines.append(f'  #{r["id"]} {r["name"]}({r["student_id"]}) → {r["tool_name"]}')
        lines.append('')
        lines.append('回复"**同意**"通过最新借用，"**通过还**"通过最新归还')
        db.close()
        return '\n'.join(lines)

    # === 通过归还 ===
    if msg_lower in ('通过还', '同意还', '归还通过', '归还同意'):
        returns = _find_pending_returns(db)
        if not returns:
            db.close()
            return '当前没有待审核的归还申请'
        rec = returns[0]
        approved = _approve_return(db, rec['id'])
        if approved:
            remaining = len(_find_pending_returns(db))
            db.close()
            resp = f'✅ 已通过 {approved["name"]}({approved["student_id"]}) 归还「{rec["tool_name"]}」'
            if remaining > 0:
                resp += f'\n还有 {remaining} 条待审核归还'
            return resp
        db.close()
        return '操作失败，请重试'

    # === 拒绝归还 ===
    if msg_lower.startswith('拒绝还') or msg_lower.startswith('驳回还'):
        returns = _find_pending_returns(db)
        if not returns:
            db.close()
            return '当前没有待审核的归还申请'
        parts = msg.split(None, 1)
        reason = parts[1] if len(parts) > 1 else ''
        rec = returns[0]
        rejected = _reject_return(db, rec['id'], reason)
        if rejected:
            remaining = len(_find_pending_returns(db))
            db.close()
            extra = f'，原因：{reason}' if reason else ''
            resp = f'❌ 已拒绝 {rejected["name"]}({rejected["student_id"]}) 归还「{rec["tool_name"]}」{extra}'
            if remaining > 0:
                resp += f'\n还有 {remaining} 条待审核归还'
            return resp
        db.close()
        return '操作失败，请重试'

    # === 同意借用 ===
    if msg_lower in ('同意', '通过', 'ok', '好', 'y', 'yes'):
        borrows = _find_pending_borrows(db)
        if not borrows:
            db.close()
            return '当前没有待审核的借用申请'
        rec = borrows[0]
        approved, tool_name = _approve_borrow(db, rec['id'])
        if approved:
            remaining = len(_find_pending_borrows(db))
            db.close()
            resp = f'✅ 已通过 {approved["name"]}({approved["student_id"]}) 借用「{tool_name}」'
            if remaining > 0:
                resp += f'\n还有 {remaining} 条待审核借用，回复"同意"继续'
            return resp
        db.close()
        return '操作失败，请重试'

    # === 拒绝借用 ===
    if msg_lower.startswith('拒绝') or msg_lower.startswith('驳回'):
        borrows = _find_pending_borrows(db)
        if not borrows:
            db.close()
            return '当前没有待审核的借用申请'
        parts = msg.split(None, 1)
        reason = parts[1] if len(parts) > 1 else ''
        rec = borrows[0]
        rejected = _reject_borrow(db, rec['id'])
        if rejected:
            remaining = len(_find_pending_borrows(db))
            db.close()
            extra = f'，原因：{reason}' if reason else ''
            resp = f'❌ 已拒绝 {rejected["name"]}({rejected["student_id"]}) 借用「{rec["tool_name"]}」{extra}'
            if remaining > 0:
                resp += f'\n还有 {remaining} 条待审核借用'
            return resp
        db.close()
        return '操作失败，请重试'

    # === 添加工具 ===
    if msg_lower.startswith('添加工具') or msg_lower.startswith('新增工具'):
        # 格式：添加工具 工具名 类别 位置 [数量]
        parts = msg.split(None, 4)
        if len(parts) < 4:
            db.close()
            valid_locations = '、'.join(_load_config().get('gpio_pins', {}).keys())
            return f'格式：添加工具 工具名 类别 位置 [数量]\n示例：添加工具 万用表 电子仪器 左1 3\n可选位置：{valid_locations}'
        tool_name = parts[1]
        category = parts[2]
        location = parts[3]
        quantity = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 1
        db.execute(
            "INSERT INTO tool (name, category, quantity, status, note, location) VALUES (?, ?, ?, '可借', '', ?)",
            (tool_name, category, quantity, location)
        )
        db.commit()
        db.close()
        count_hint = f' ×{quantity}' if quantity > 1 else ''
        return f'✅ 已添加工具：{tool_name}{count_hint}（类别：{category}，位置：{location}）'

    # === 查询未归还 ===
    if msg_lower.startswith('还'):
        parts = msg.split(None, 1)
        keyword = parts[1] if len(parts) > 1 and not parts[1].startswith('还') else ''
        if not keyword:
            keyword = msg[1:].strip() if len(msg) > 1 else ''
        if keyword:
            rows = db.execute('''
                SELECT br.*, t.name AS tool_name FROM borrow_record br
                JOIN tool t ON br.tool_id = t.id
                WHERE (br.student_id LIKE ? OR br.name LIKE ?) AND br.status IN ('borrowed','pending')
                ORDER BY br.borrow_time DESC
            ''', (f'%{keyword}%', f'%{keyword}%')).fetchall()
            if not rows:
                db.close()
                return f'未找到 {keyword} 的未归还记录'
            lines = [f'📋 **{keyword}** 的未归还记录：']
            for r in rows:
                status = '⏳待审核' if r['status'] == 'pending' else '📌借出中'
                lines.append(f'  #{r["id"]} {r["tool_name"]} 借出：{r["borrow_time"][:10]} 预计还：{r["expected_return"]} {status}')
            db.close()
            return '\n'.join(lines)

    db.close()
    return '未识别的指令，回复"帮助"查看可用指令'
