"""
QQ 双向消息处理模块 —— 接收 QQ 指令并执行操作
通过 NapCat WebSocket 接收消息，解析指令后操作数据库
"""
import json
import sqlite3
import threading
import time
from datetime import datetime
import websocket

from notify import borrow_approved_notify, borrow_rejected_notify, _send

DATABASE = 'lab_tools.db'
WS_URL = 'ws://localhost:3002'
TOKEN = 'labtool2024'


def _get_db():
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    return db


def _find_pending_borrows(db):
    """获取所有待审核借用记录"""
    return db.execute('''
        SELECT br.*, t.name AS tool_name
        FROM borrow_record br
        JOIN tool t ON br.tool_id = t.id
        WHERE br.status = 'pending_borrow'
        ORDER BY br.borrow_time DESC
    ''').fetchall()


def _approve_borrow(db, record_id):
    """通过借用申请"""
    rec = db.execute(
        "SELECT * FROM borrow_record WHERE id=? AND status='pending_borrow'",
        (record_id,)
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
    db.commit()
    return rec


def _reject_borrow(db, record_id, reason=''):
    """拒绝借用申请"""
    rec = db.execute(
        "SELECT * FROM borrow_record WHERE id=? AND status='pending_borrow'",
        (record_id,)
    ).fetchone()
    if not rec:
        return None
    db.execute("DELETE FROM borrow_record WHERE id=?", (record_id,))
    db.commit()
    return rec


# 消息去重，防止重复处理
_seen_ids = set()

def _handle_message(data):
    """处理收到的私聊消息"""
    if data.get('post_type') != 'message':
        return
    if data.get('message_type') != 'private':
        return

    msg_id = data.get('message_id')
    if msg_id and msg_id in _seen_ids:
        return
    if msg_id:
        _seen_ids.add(msg_id)
        if len(_seen_ids) > 200:
            _seen_ids.clear()

    msg = data.get('raw_message', '').strip()
    sender_id = str(data.get('sender', {}).get('user_id', ''))
    if not msg or not sender_id:
        return

    # 只响应管理员的指令
    import json as _json, os as _os
    with open(_os.path.join(_os.path.dirname(__file__), 'config.json')) as _f:
        admin_id = str(_json.load(_f).get('user_id', ''))
    if sender_id != admin_id:
        _send('你没有权限执行此操作', target_id=sender_id)
        return

    db = _get_db()
    msg_lower = msg.lower()

    # === 指令：同意 / 通过 ===
    if msg_lower in ('同意', '通过', 'ok', '好', 'y', 'yes'):
        pending = _find_pending_borrows(db)
        if not pending:
            _send('当前没有待审核的借用申请', target_id=sender_id)
            db.close()
            return
        # 自动选最新一条
        rec = pending[0]
        approved = _approve_borrow(db, rec['id'])
        if approved:
            tool_name = rec['tool_name']
            _send(
                f'✅ 已通过 {approved["name"]}({approved["student_id"]}) 借用「{tool_name}」',
                target_id=sender_id
            )
            borrow_approved_notify(tool_name, approved['name'], approved['student_id'], approved['qq'])
            # 还有待审核的提示
            remaining = len(_find_pending_borrows(db))
            if remaining > 0:
                _send(f'还有 {remaining} 条待审核借用，回复"同意"继续', target_id=sender_id)
        db.close()
        return

    # === 指令：拒绝 ===
    if msg_lower.startswith('拒绝') or msg_lower.startswith('驳回'):
        pending = _find_pending_borrows(db)
        if not pending:
            _send('当前没有待审核的借用申请', target_id=sender_id)
            db.close()
            return
        # 提取原因
        parts = msg.split(None, 1)
        reason = parts[1] if len(parts) > 1 else ''
        rec = pending[0]
        rejected = _reject_borrow(db, rec['id'], reason)
        if rejected:
            extra = f'，原因：{reason}' if reason else ''
            _send(
                f'❌ 已拒绝 {rejected["name"]}({rejected["student_id"]}) 借用「{rec["tool_name"]}」{extra}',
                target_id=sender_id
            )
            borrow_rejected_notify(rec['tool_name'], rejected['name'], rejected['student_id'], rejected['qq'], reason)
            remaining = len(_find_pending_borrows(db))
            if remaining > 0:
                _send(f'还有 {remaining} 条待审核借用，回复"同意/拒绝"继续', target_id=sender_id)
        db.close()
        return

    # === 指令：查看待审核 ===
    if msg_lower in ('列表', '待审核', 'list', '查看', '状态'):
        pending = _find_pending_borrows(db)
        if not pending:
            _send('当前没有待审核的借用申请', target_id=sender_id)
        else:
            lines = [f'📋 待审核借用（{len(pending)} 条）：']
            for r in pending:
                lines.append(f'  #{r["id"]} {r["name"]}({r["student_id"]}) → {r["tool_name"]} 预计归还：{r["expected_return"]}')
            lines.append('回复"同意"通过最新，回复"拒绝"驳回最新')
            _send('\n'.join(lines), target_id=sender_id)
        db.close()
        return

    # === 指令：添加工具 ===
    if msg_lower.startswith('添加工具') or msg_lower.startswith('新增工具'):
        # 格式：添加工具 工具名 类别 [数量]
        parts = msg.split(None, 3)
        if len(parts) < 3:
            _send('格式：添加工具 工具名 类别 [数量]\n示例：添加工具 万用表 电子仪器 3', target_id=sender_id)
            db.close()
            return
        tool_name = parts[1]
        category = parts[2]
        quantity = int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 1
        db.execute(
            "INSERT INTO tool (name, category, quantity, status, note) VALUES (?, ?, ?, '可借', '')",
            (tool_name, category, quantity)
        )
        db.commit()
        count_hint = f'×{quantity}' if quantity > 1 else ''
        _send(f'✅ 已添加工具：{tool_name} {count_hint}（类别：{category}）', target_id=sender_id)
        db.close()
        return

    # === 指令：帮助 ===
    if msg_lower in ('帮助', 'help', '指令', '?'):
        _send(
            '📋 可用指令：\n'
            '  同意 / 通过 — 通过最新一条借用申请\n'
            '  拒绝 [原因] — 拒绝最新一条借用申请\n'
            '  列表 — 查看所有待审核借用\n'
            '  添加工具 名称 类别 [数量] — 添加新工具\n'
            '  帮助 — 显示此帮助',
            target_id=sender_id
        )
        db.close()
        return

    db.close()


def on_message(ws, message):
    """WebSocket 收到消息"""
    try:
        data = json.loads(message)
        _handle_message(data)
    except Exception:
        pass


def on_error(ws, error):
    print(f'[qq_bot] WebSocket error: {error}')


def on_close(ws, close_status_code, close_msg):
    print(f'[qq_bot] WebSocket closed, 5s后重连...')
    time.sleep(5)
    start_bot()


def on_open(ws):
    print('[qq_bot] WebSocket 已连接，开始接收QQ消息')


def start_bot():
    """启动 QQ 双向消息监听"""
    ws = websocket.WebSocketApp(
        WS_URL,
        header={'Authorization': f'Bearer {TOKEN}'},
        on_message=on_message,
        on_error=on_error,
        on_close=on_close,
        on_open=on_open,
    )
    ws.run_forever()


if __name__ == '__main__':
    start_bot()
