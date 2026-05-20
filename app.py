"""
实验室工具借还登记系统 - Flask 后端
运行方式: python3 app.py
访问地址: http://localhost:5000
"""

import sqlite3
from datetime import datetime
from flask import (Flask, render_template, request, redirect,
                   url_for, session, flash, g)
from notify import (borrow_request_notify, borrow_approved_notify, borrow_rejected_notify,
                    return_request_notify, return_approved_notify, return_rejected_notify,
                    overdue_notify, list_groups)

app = Flask(__name__)
app.secret_key = 'lab_tool_system_secret_2024'  # 用于 session 加密，可自行修改

DATABASE = 'lab_tools.db'   # 数据库文件名，会自动在同目录创建
ADMIN_USER = 'admin'        # 管理员账号（可修改）
ADMIN_PASS = 'admin123'     # 管理员密码（请修改为更安全的密码）


# ============================================================
# 数据库连接与初始化
# ============================================================

def get_db():
    """获取数据库连接（每次请求共用一个连接）"""
    if 'db' not in g:
        g.db = sqlite3.connect(DATABASE)
        g.db.row_factory = sqlite3.Row  # 让查询结果可以用列名访问
    return g.db


@app.teardown_appcontext
def close_db(error):
    """请求结束后自动关闭数据库连接"""
    db = g.pop('db', None)
    if db is not None:
        db.close()


def init_db():
    """初始化数据库：创建表结构"""
    db = sqlite3.connect(DATABASE)
    db.execute('''
        CREATE TABLE IF NOT EXISTS tool (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            name     TEXT NOT NULL,
            category TEXT NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 1,
            status   TEXT NOT NULL DEFAULT '可借',
            note     TEXT DEFAULT ''
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS borrow_record (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            tool_id         INTEGER NOT NULL,
            student_id      TEXT NOT NULL,
            name            TEXT NOT NULL,
            phone           TEXT NOT NULL,
            qq              TEXT NOT NULL,
            borrow_time     TEXT NOT NULL,
            expected_return TEXT NOT NULL,
            actual_return   TEXT DEFAULT NULL,
            borrow_count    INTEGER NOT NULL DEFAULT 1,
            status          TEXT NOT NULL DEFAULT 'borrowed',
            note            TEXT DEFAULT '',
            FOREIGN KEY (tool_id) REFERENCES tool(id)
        )
    ''')
    db.commit()
    db.close()
    print("数据库初始化完成")


def is_overdue(expected_return_str, status):
    """判断是否超期（仅未归还状态可超期，待审核和已归还不算超期）"""
    if status in ('returned', 'pending'):
        return False
    try:
        # 支持两种格式：年月日 或 年月日T时分
        if 'T' in expected_return_str:
            expected = datetime.strptime(expected_return_str, '%Y-%m-%dT%H:%M')
            return datetime.now() > expected
        else:
            expected_date = datetime.strptime(expected_return_str, '%Y-%m-%d').date()
            return datetime.now().date() > expected_date
    except Exception:
        return False


def get_available_tools(db):
    """获取可借工具列表，含可用数量"""
    rows = db.execute(
        "SELECT * FROM tool WHERE status='可借' ORDER BY id"
    ).fetchall()
    tools = []
    for t in rows:
        t_dict = dict(t)
        borrowed = db.execute(
            "SELECT COALESCE(SUM(borrow_count),0) FROM borrow_record WHERE tool_id=? AND status IN ('borrowed','pending','pending_borrow')",
            (t['id'],)
        ).fetchone()[0]
        t_dict['available'] = t['quantity'] - borrowed
        tools.append(t_dict)
    return tools


def format_dt(dt_str):
    """把数据库时间字符串格式化成可读格式"""
    if not dt_str:
        return '-'
    try:
        if 'T' in dt_str:
            dt = datetime.strptime(dt_str, '%Y-%m-%dT%H:%M')
            return dt.strftime('%Y-%m-%d %H:%M')
        else:
            dt = datetime.strptime(dt_str, '%Y-%m-%d')
            return dt.strftime('%Y-%m-%d')
    except Exception:
        return dt_str


# ============================================================
# 首页
# ============================================================

@app.route('/')
def index():
    return render_template('index.html')


# ============================================================
# 借用工具
# ============================================================

@app.route('/borrow', methods=['GET', 'POST'])
def borrow():
    db = get_db()
    today_str = datetime.now().strftime('%Y-%m-%d')

    if request.method == 'POST':
        # 读取表单数据
        student_id = request.form.get('student_id', '').strip()
        name       = request.form.get('name', '').strip()
        phone      = request.form.get('phone', '').strip()
        qq         = request.form.get('qq', '').strip()
        tool_id    = request.form.get('tool_id', '').strip()
        expected   = request.form.get('expected_return', '').strip()
        borrow_qty = request.form.get('borrow_count', '1').strip()
        note       = request.form.get('note', '').strip()

        # 验证借用量
        try:
            borrow_count = int(borrow_qty)
            if borrow_count < 1:
                raise ValueError
        except ValueError:
            borrow_count = 1

        # 基本校验
        if not all([student_id, name, phone, qq, tool_id, expected]):
            flash('请填写所有必填信息并选择工具', 'warning')
            tools = get_available_tools(db)
            return render_template('borrow.html', tools=tools,
                                   today_str=today_str, form_data=request.form)

        # 再次确认工具状态（防止并发）
        tool = db.execute(
            "SELECT * FROM tool WHERE id=? AND status='可借'", (tool_id,)
        ).fetchone()
        if not tool:
            flash('该工具已被借出或不可借，请重新选择', 'danger')
            tools = get_available_tools(db)
            return render_template('borrow.html', tools=tools,
                                   today_str=today_str, form_data=request.form)

        # 检查可用数量（含待审核借用）
        borrowed_total = db.execute(
            "SELECT COALESCE(SUM(borrow_count),0) FROM borrow_record WHERE tool_id=? AND status IN ('borrowed','pending','pending_borrow')",
            (tool_id,)
        ).fetchone()[0]
        available = tool['quantity'] - borrowed_total
        if borrow_count > available:
            flash(f'该工具仅剩 {available} 台可借，请重新选择数量', 'danger')
            tools = get_available_tools(db)
            return render_template('borrow.html', tools=tools,
                                   today_str=today_str, form_data=request.form)

        # 写入借用记录（状态为待审核）
        borrow_time = datetime.now().strftime('%Y-%m-%dT%H:%M')
        db.execute('''
            INSERT INTO borrow_record
              (tool_id, student_id, name, phone, qq,
               borrow_time, expected_return, borrow_count, status, note)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending_borrow', ?)
        ''', (tool_id, student_id, name, phone, qq,
              borrow_time, expected, borrow_count, note))
        db.commit()

        count_hint = f' ×{borrow_count}' if borrow_count > 1 else ''
        flash(f'借用申请已提交！工具「{tool["name"]}」{count_hint} 等待管理员审核', 'success')
        borrow_request_notify(tool['name'], name, student_id, borrow_count, expected)
        return redirect(url_for('index'))

    # GET：展示可借工具列表（含可用数量）
    tools = get_available_tools(db)
    return render_template('borrow.html', tools=tools, today_str=today_str)


# ============================================================
# 归还工具
# ============================================================

@app.route('/return', methods=['GET', 'POST'])
def return_tool():
    db = get_db()
    records = []
    searched = False
    query_type  = request.args.get('query_type', 'student_id')
    query_value = request.args.get('query_value', '').strip()

    query_type_labels = {
        'student_id': '学号',
        'name':       '姓名',
        'tool_name':  '工具名称'
    }

    if request.method == 'POST':
        # 提交归还申请（进入待审核状态）
        record_ids = request.form.getlist('record_ids')
        qt  = request.form.get('query_type', 'student_id')
        qv  = request.form.get('query_value', '')

        if not record_ids:
            flash('请至少选择一件要归还的工具', 'warning')
            return redirect(url_for('return_tool',
                                    query_type=qt, query_value=qv))

        submitted_count = 0
        notify_records = []
        for rid in record_ids:
            rec = db.execute(
                "SELECT br.*, t.name AS tool_name FROM borrow_record br JOIN tool t ON br.tool_id=t.id WHERE br.id=? AND br.status IN ('borrowed', 'pending')",
                (rid,)
            ).fetchone()
            if rec and rec['status'] != 'pending':
                db.execute(
                    "UPDATE borrow_record SET status='pending' WHERE id=?",
                    (rid,)
                )
                submitted_count += 1
                notify_records.append((rec['tool_name'], rec['name'], rec['student_id']))
            elif rec and rec['status'] == 'pending':
                pass  # 已经在待审核中，跳过

        db.commit()
        if submitted_count > 0:
            return_request_notify(notify_records)
        flash(f'已提交 {submitted_count} 件工具的归还申请，请等待管理员审核', 'success')
        return redirect(url_for('index'))

    # GET：查询未归还记录（含待审核的）
    if query_value:
        searched = True
        if query_type == 'tool_name':
            rows = db.execute('''
                SELECT br.*, t.name AS tool_name
                FROM borrow_record br
                JOIN tool t ON br.tool_id = t.id
                WHERE t.name LIKE ? AND br.status IN ('borrowed', 'pending')
                ORDER BY br.borrow_time DESC
            ''', (f'%{query_value}%',)).fetchall()
        elif query_type == 'name':
            rows = db.execute('''
                SELECT br.*, t.name AS tool_name
                FROM borrow_record br
                JOIN tool t ON br.tool_id = t.id
                WHERE br.name LIKE ? AND br.status IN ('borrowed', 'pending')
                ORDER BY br.borrow_time DESC
            ''', (f'%{query_value}%',)).fetchall()
        else:
            rows = db.execute('''
                SELECT br.*, t.name AS tool_name
                FROM borrow_record br
                JOIN tool t ON br.tool_id = t.id
                WHERE br.student_id LIKE ? AND br.status IN ('borrowed', 'pending')
                ORDER BY br.borrow_time DESC
            ''', (f'%{query_value}%',)).fetchall()

        for row in rows:
            records.append({
                'id':              row['id'],
                'tool_name':       row['tool_name'],
                'name':            row['name'],
                'student_id':      row['student_id'],
                'borrow_time':     format_dt(row['borrow_time']),
                'expected_return': format_dt(row['expected_return']),
                'borrow_count':    row['borrow_count'],
                'is_overdue':      is_overdue(row['expected_return'], row['status']),
                'status':          row['status'],
            })

    return render_template('return.html',
                           records=records,
                           searched=searched,
                           query_type=query_type,
                           query_value=query_value,
                           query_type_label=query_type_labels.get(query_type, ''))


# ============================================================
# 管理员登录 / 退出
# ============================================================

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if session.get('admin'):
        return redirect(url_for('admin_dashboard'))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        if username == ADMIN_USER and password == ADMIN_PASS:
            session['admin'] = True
            flash('登录成功，欢迎使用管理后台', 'success')
            return redirect(url_for('admin_dashboard'))
        else:
            flash('账号或密码错误，请重试', 'danger')

    return render_template('admin/login.html',
                           username=request.form.get('username', ''))


@app.route('/admin/logout')
def admin_logout():
    session.pop('admin', None)
    flash('已退出管理员账号', 'info')
    return redirect(url_for('index'))


def require_admin():
    """检查是否已登录管理员，未登录则跳转"""
    if not session.get('admin'):
        flash('请先登录管理员账号', 'warning')
        return redirect(url_for('admin_login'))
    return None


# ============================================================
# 管理员：仪表盘首页
# ============================================================

@app.route('/admin/dashboard')
def admin_dashboard():
    redir = require_admin()
    if redir:
        return redir

    db = get_db()
    today_str = datetime.now().strftime('%Y-%m-%d')

    # 统计数据
    total_tools = db.execute("SELECT COUNT(*) FROM tool").fetchone()[0]

    borrowed_count = db.execute(
        "SELECT COUNT(*) FROM borrow_record WHERE status='borrowed'"
    ).fetchone()[0]

    borrow_pending_count = db.execute(
        "SELECT COUNT(*) FROM borrow_record WHERE status='pending_borrow'"
    ).fetchone()[0]

    pending_count = db.execute(
        "SELECT COUNT(*) FROM borrow_record WHERE status='pending'"
    ).fetchone()[0]

    overdue_rows = db.execute('''
        SELECT br.*, t.name AS tool_name
        FROM borrow_record br
        JOIN tool t ON br.tool_id = t.id
        WHERE br.status = 'borrowed' AND br.expected_return < ?
        ORDER BY br.expected_return ASC
    ''', (today_str,)).fetchall()

    overdue_count = len(overdue_rows)

    # 超期人员及联系方式
    overdue_list = []
    for row in overdue_rows:
        overdue_list.append({
            'tool_name':       row['tool_name'],
            'student_id':      row['student_id'],
            'name':            row['name'],
            'phone':           row['phone'],
            'qq':              row['qq'],
            'borrow_time':     format_dt(row['borrow_time']),
            'expected_return': format_dt(row['expected_return']),
            'borrow_count':    row['borrow_count'],
        })

    return render_template('admin/dashboard.html',
                           total_tools=total_tools,
                           borrowed_count=borrowed_count,
                           borrow_pending_count=borrow_pending_count,
                           pending_count=pending_count,
                           overdue_count=overdue_count,
                           overdue_list=overdue_list)


# ============================================================
# 管理员：归还审核
# ============================================================

@app.route('/admin/review')
def admin_review():
    redir = require_admin()
    if redir:
        return redir

    db = get_db()

    # 归还审核
    return_rows = db.execute('''
        SELECT br.*, t.name AS tool_name
        FROM borrow_record br
        JOIN tool t ON br.tool_id = t.id
        WHERE br.status = 'pending'
        ORDER BY br.borrow_time DESC
    ''').fetchall()

    pending_list = []
    for row in return_rows:
        pending_list.append({
            'id':              row['id'],
            'tool_name':       row['tool_name'],
            'student_id':      row['student_id'],
            'name':            row['name'],
            'phone':           row['phone'],
            'borrow_time':     format_dt(row['borrow_time']),
            'expected_return': format_dt(row['expected_return']),
            'borrow_count':    row['borrow_count'],
            'is_overdue':      is_overdue(row['expected_return'], 'borrowed'),
        })

    # 借用审核
    borrow_rows = db.execute('''
        SELECT br.*, t.name AS tool_name
        FROM borrow_record br
        JOIN tool t ON br.tool_id = t.id
        WHERE br.status = 'pending_borrow'
        ORDER BY br.borrow_time DESC
    ''').fetchall()

    pending_borrow_list = []
    for row in borrow_rows:
        pending_borrow_list.append({
            'id':              row['id'],
            'tool_name':       row['tool_name'],
            'student_id':      row['student_id'],
            'name':            row['name'],
            'phone':           row['phone'],
            'borrow_time':     format_dt(row['borrow_time']),
            'expected_return': format_dt(row['expected_return']),
            'borrow_count':    row['borrow_count'],
        })

    return render_template('admin/review.html',
                           pending_list=pending_list,
                           pending_borrow_list=pending_borrow_list)


@app.route('/admin/review/approve/<int:record_id>', methods=['POST'])
def admin_approve(record_id):
    redir = require_admin()
    if redir:
        return redir

    db = get_db()
    rec = db.execute(
        "SELECT * FROM borrow_record WHERE id=? AND status='pending'",
        (record_id,)
    ).fetchone()

    if rec:
        actual_return = datetime.now().strftime('%Y-%m-%dT%H:%M')
        db.execute('''
            UPDATE borrow_record
            SET actual_return=?, status='returned'
            WHERE id=?
        ''', (actual_return, record_id))

        # 归还后若有可用数量，恢复可借状态
        borrowed_total = db.execute(
            "SELECT COALESCE(SUM(borrow_count),0) FROM borrow_record WHERE tool_id=? AND status IN ('borrowed','pending','pending_borrow')",
            (rec['tool_id'],)
        ).fetchone()[0]
        tool = db.execute("SELECT quantity FROM tool WHERE id=?", (rec['tool_id'],)).fetchone()
        if tool and borrowed_total < tool['quantity']:
            db.execute("UPDATE tool SET status='可借' WHERE id=?", (rec['tool_id'],))

        db.commit()
        # 通知：需要 join tool 获取工具名
        tool = db.execute("SELECT name FROM tool WHERE id=?", (rec['tool_id'],)).fetchone()
        if tool:
            return_approved_notify(tool['name'], rec['name'], rec['student_id'])
        flash(f'归还审核已通过，工具已恢复为可借状态', 'success')
    else:
        flash('该记录已处理或不存在', 'warning')

    return redirect(url_for('admin_review'))


@app.route('/admin/review/reject/<int:record_id>', methods=['POST'])
def admin_reject(record_id):
    redir = require_admin()
    if redir:
        return redir

    db = get_db()
    rec = db.execute(
        "SELECT * FROM borrow_record WHERE id=? AND status='pending'",
        (record_id,)
    ).fetchone()

    if rec:
        reason = request.form.get('reason', '').strip()
        note = f'审核不通过'
        if reason:
            note += f'：{reason}'
        db.execute(
            "UPDATE borrow_record SET status='borrowed', note=? WHERE id=?",
            (note, record_id)
        )
        db.commit()
        tool = db.execute("SELECT name FROM tool WHERE id=?", (rec['tool_id'],)).fetchone()
        if tool:
            return_rejected_notify(tool['name'], rec['name'], rec['student_id'], reason)
        flash(f'归还审核未通过，记录已恢复为未归还状态', 'warning')
    else:
        flash('该记录已处理或不存在', 'warning')

    return redirect(url_for('admin_review'))


# ============================================================
# 管理员：借用审核
# ============================================================

@app.route('/admin/review/approve-borrow/<int:record_id>', methods=['POST'])
def admin_approve_borrow(record_id):
    redir = require_admin()
    if redir:
        return redir

    db = get_db()
    rec = db.execute(
        "SELECT * FROM borrow_record WHERE id=? AND status='pending_borrow'",
        (record_id,)
    ).fetchone()

    if rec:
        db.execute(
            "UPDATE borrow_record SET status='borrowed' WHERE id=?",
            (record_id,)
        )

        # 检查是否全部借完
        borrowed_total = db.execute(
            "SELECT COALESCE(SUM(borrow_count),0) FROM borrow_record WHERE tool_id=? AND status IN ('borrowed','pending','pending_borrow')",
            (rec['tool_id'],)
        ).fetchone()[0]
        tool = db.execute("SELECT quantity FROM tool WHERE id=?", (rec['tool_id'],)).fetchone()
        if tool and borrowed_total >= tool['quantity']:
            db.execute("UPDATE tool SET status='已借出' WHERE id=?", (rec['tool_id'],))

        db.commit()
        tool = db.execute("SELECT name FROM tool WHERE id=?", (rec['tool_id'],)).fetchone()
        if tool:
            borrow_approved_notify(tool['name'], rec['name'], rec['student_id'], rec['qq'])
        flash(f'借用申请已通过，工具「{tool["name"]}」已登记借出', 'success')
    else:
        flash('该记录已处理或不存在', 'warning')

    return redirect(url_for('admin_review'))


@app.route('/admin/review/reject-borrow/<int:record_id>', methods=['POST'])
def admin_reject_borrow(record_id):
    redir = require_admin()
    if redir:
        return redir

    db = get_db()
    rec = db.execute(
        "SELECT * FROM borrow_record WHERE id=? AND status='pending_borrow'",
        (record_id,)
    ).fetchone()

    if rec:
        reason = request.form.get('reason', '').strip()
        db.execute("DELETE FROM borrow_record WHERE id=?", (record_id,))
        db.commit()
        tool = db.execute("SELECT name FROM tool WHERE id=?", (rec['tool_id'],)).fetchone()
        if tool:
            borrow_rejected_notify(tool['name'], rec['name'], rec['student_id'], rec['qq'], reason)
        flash(f'借用申请已拒绝，记录已删除', 'warning')
    else:
        flash('该记录已处理或不存在', 'warning')

    return redirect(url_for('admin_review'))


# ============================================================
# 管理员：工具管理
# ============================================================

@app.route('/admin/tools')
def admin_tools():
    redir = require_admin()
    if redir:
        return redir

    db = get_db()
    raw_tools = db.execute("SELECT * FROM tool ORDER BY id").fetchall()
    tools = []
    for t in raw_tools:
        t_dict = dict(t)
        borrowed = db.execute(
            "SELECT COALESCE(SUM(borrow_count),0) FROM borrow_record WHERE tool_id=? AND status IN ('borrowed','pending','pending_borrow')",
            (t['id'],)
        ).fetchone()[0]
        t_dict['borrowed_count'] = borrowed
        t_dict['available'] = t['quantity'] - borrowed
        tools.append(t_dict)

    # 统计数据（基于实际借出/可用数量，而非 status 字段）
    stats = {
        'total':     len(tools),
        'total_qty': sum(t['quantity'] for t in tools),
        'available': sum(1 for t in tools if t['available'] > 0),
        'borrowed':  sum(1 for t in tools if t['borrowed_count'] > 0),
        'other':     sum(1 for t in tools
                         if t['status'] not in ('可借', '已借出')),
    }
    return render_template('admin/tools.html', tools=tools, stats=stats)


@app.route('/admin/tools/add', methods=['POST'])
def admin_add_tool():
    redir = require_admin()
    if redir:
        return redir

    db = get_db()
    name     = request.form.get('name', '').strip()
    category = request.form.get('category', '').strip()
    quantity = request.form.get('quantity', '1').strip()
    note     = request.form.get('note', '').strip()

    if not all([name, category]):
        flash('请填写工具名称和类别', 'warning')
        return redirect(url_for('admin_tools'))

    try:
        qty = int(quantity)
        if qty < 1:
            raise ValueError
    except ValueError:
        flash('数量请输入大于0的整数', 'warning')
        return redirect(url_for('admin_tools'))

    db.execute('''
        INSERT INTO tool (name, category, quantity, status, note)
        VALUES (?, ?, ?, '可借', ?)
    ''', (name, category, qty, note))
    db.commit()
    flash(f'工具「{name}」×{qty} 添加成功', 'success')

    return redirect(url_for('admin_tools'))


@app.route('/admin/tools/edit/<int:tool_id>', methods=['POST'])
def admin_edit_tool(tool_id):
    redir = require_admin()
    if redir:
        return redir

    db = get_db()
    name     = request.form.get('name', '').strip()
    category = request.form.get('category', '').strip()
    quantity = request.form.get('quantity', '1').strip()
    status   = request.form.get('status', '可借').strip()
    note     = request.form.get('note', '').strip()

    try:
        qty = int(quantity)
        if qty < 1:
            raise ValueError
    except ValueError:
        qty = 1

    db.execute('''
        UPDATE tool
        SET name=?, category=?, quantity=?, status=?, note=?
        WHERE id=?
    ''', (name, category, qty, status, note, tool_id))
    db.commit()
    flash(f'工具「{name}」信息已更新', 'success')
    return redirect(url_for('admin_tools'))


@app.route('/admin/tools/delete/<int:tool_id>')
def admin_delete_tool(tool_id):
    redir = require_admin()
    if redir:
        return redir

    db = get_db()
    # 检查是否有未归还或待审核记录
    active = db.execute(
        "SELECT COALESCE(SUM(borrow_count),0) FROM borrow_record WHERE tool_id=? AND status IN ('borrowed','pending','pending_borrow')",
        (tool_id,)
    ).fetchone()
    if active and active[0] > 0:
        flash('该工具当前有未归还或待审核记录，无法删除', 'danger')
        return redirect(url_for('admin_tools'))

    db.execute("DELETE FROM tool WHERE id=?", (tool_id,))
    db.commit()
    flash('工具已删除', 'success')
    return redirect(url_for('admin_tools'))


# ============================================================
# 管理员：借还记录查询
# ============================================================

@app.route('/admin/records')
def admin_records():
    redir = require_admin()
    if redir:
        return redir

    db = get_db()

    filter_type = request.args.get('filter_type', 'all')
    filters = {
        'student_id': request.args.get('student_id', '').strip(),
        'name':       request.args.get('name', '').strip(),
        'phone':      request.args.get('phone', '').strip(),
        'tool_name':  request.args.get('tool_name', '').strip(),
        'date_from':  request.args.get('date_from', '').strip(),
        'date_to':    request.args.get('date_to', '').strip(),
    }

    # 构建查询条件
    sql = '''
        SELECT br.*, t.name AS tool_name
        FROM borrow_record br
        JOIN tool t ON br.tool_id = t.id
        WHERE 1=1
    '''
    params = []

    if filter_type == 'borrowed':
        sql += " AND br.status = 'borrowed'"
    elif filter_type == 'returned':
        sql += " AND br.status = 'returned'"
    elif filter_type == 'pending':
        sql += " AND br.status = 'pending'"
    elif filter_type == 'pending_borrow':
        sql += " AND br.status = 'pending_borrow'"
    elif filter_type == 'overdue':
        sql += " AND br.status = 'borrowed' AND br.expected_return < ?"
        params.append(datetime.now().strftime('%Y-%m-%d'))

    if filters['student_id']:
        sql += " AND br.student_id LIKE ?"
        params.append(f"%{filters['student_id']}%")
    if filters['name']:
        sql += " AND br.name LIKE ?"
        params.append(f"%{filters['name']}%")
    if filters['phone']:
        sql += " AND br.phone LIKE ?"
        params.append(f"%{filters['phone']}%")
    if filters['tool_name']:
        sql += " AND t.name LIKE ?"
        params.append(f"%{filters['tool_name']}%")
    if filters['date_from']:
        sql += " AND br.borrow_time >= ?"
        params.append(filters['date_from'] + 'T00:00')
    if filters['date_to']:
        sql += " AND br.borrow_time <= ?"
        params.append(filters['date_to'] + 'T23:59')

    sql += " ORDER BY br.borrow_time DESC"
    rows = db.execute(sql, params).fetchall()

    records = []
    for row in rows:
        records.append({
            'id':              row['id'],
            'tool_name':       row['tool_name'],
            'student_id':      row['student_id'],
            'name':            row['name'],
            'phone':           row['phone'],
            'borrow_time':     format_dt(row['borrow_time']),
            'expected_return': format_dt(row['expected_return']),
            'actual_return':   format_dt(row['actual_return']),
            'borrow_count':    row['borrow_count'],
            'status':          row['status'],
            'is_overdue':      is_overdue(row['expected_return'], row['status']),
        })

    # 统计
    all_rows = db.execute("SELECT status, expected_return FROM borrow_record").fetchall()
    today_str = datetime.now().strftime('%Y-%m-%d')
    stats = {
        'total':    len(all_rows),
        'borrowed': sum(1 for r in all_rows if r['status'] == 'borrowed'),
        'returned': sum(1 for r in all_rows if r['status'] == 'returned'),
        'pending':  sum(1 for r in all_rows if r['status'] == 'pending'),
        'pending_borrow': sum(1 for r in all_rows if r['status'] == 'pending_borrow'),
        'overdue':  sum(1 for r in all_rows
                        if r['status'] == 'borrowed'
                        and r['expected_return'] < today_str),
    }

    return render_template('admin/records.html',
                           records=records,
                           stats=stats,
                           filter_type=filter_type,
                           filters=filters)


# ============================================================
# QQ 机器人管理接口
# ============================================================

@app.route('/admin/qq-groups')
def admin_qq_groups():
    """查看机器人加入的群聊，获取 group_id（QQ群号）"""
    redir = require_admin()
    if redir:
        return redir
    groups = list_groups()
    if not groups:
        return '<h3>未找到群聊</h3><p>请确保 NapCat 已运行且 QQ 已登录并加入群聊</p>'
    html = '<h3>机器人已加入的群聊</h3><ul>'
    for g in groups:
        gid = g.get('group_id', '未知')
        gname = g.get('group_name', '未知')
        html += f'<li>群名: {gname} | 群号: <code>{gid}</code></li>'
    html += '</ul><p>把 <code>group_id</code>（QQ群号）填入 config.json 的 group_id 字段，并把 enabled 设为 true</p>'
    return html


# ============================================================
# 超期提醒接口（供定时任务 / cron 调用）
# ============================================================

@app.route('/admin/overdue-notify')
def admin_overdue_notify():
    """触发超期提醒 QQ 通知（由 crontab 定时调用）"""
    db = get_db()
    today_str = datetime.now().strftime('%Y-%m-%d')
    rows = db.execute('''
        SELECT br.*, t.name AS tool_name
        FROM borrow_record br
        JOIN tool t ON br.tool_id = t.id
        WHERE br.status = 'borrowed' AND br.expected_return < ?
        ORDER BY br.expected_return ASC
    ''', (today_str,)).fetchall()

    overdue_list = []
    for row in rows:
        overdue_list.append({
            'tool_name':       row['tool_name'],
            'student_name':    row['name'],
            'student_id':      row['student_id'],
            'phone':           row['phone'],
            'qq':              row['qq'],
            'expected_return': row['expected_return'],
        })

    if overdue_list:
        overdue_notify(overdue_list)
        return f'已发送 {len(overdue_list)} 条超期通知'
    return '当前无超期记录'


# ============================================================
# 启动入口
# ============================================================

if __name__ == '__main__':
    import socket, fcntl, struct
    init_db()

    # 自动检测所有局域网 IP
    ips = set()
    for iface in socket.if_nameindex():
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            ip = socket.inet_ntoa(fcntl.ioctl(
                s.fileno(), 0x8915,
                struct.pack('256s', iface[1][:15].encode())
            )[20:24])
            if not ip.startswith('127.') and not ip.startswith('169.254'):
                ips.add(ip)
        except Exception:
            pass

    print("=" * 50)
    print("实验室工具借还系统已启动")
    print("管理员账号: admin  密码: admin123")
    print()
    print("本机访问: http://localhost:5000")
    if ips:
        print("手机/其他设备访问:")
        for ip in sorted(ips):
            print(f"  http://{ip}:5000")
    else:
        print("（未检测到局域网IP）")
    print("=" * 50)
    app.run(host='0.0.0.0', port=5000, debug=False)
