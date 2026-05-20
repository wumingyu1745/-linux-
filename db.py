#!/usr/bin/env python3
"""查看 SQLite 数据库内容"""
import sqlite3, os

DB = os.path.join(os.path.dirname(__file__), 'lab_tools.db')
if not os.path.exists(DB):
    print('数据库文件不存在，请先运行 app.py')
    exit(1)

db = sqlite3.connect(DB)
db.row_factory = sqlite3.Row

print('═══ 工具表 ═══')
for r in db.execute('SELECT id, name, category, status, note FROM tool'):
    print(f'  [{r["id"]}] {r["name"]} | {r["category"]} | {r["status"]} | {r["note"] or "-"}')

print()
print('═══ 借还记录 ═══')
for r in db.execute('''
    SELECT br.id, t.name AS tool, br.name AS person, br.student_id,
           br.status, br.borrow_count, br.borrow_time, br.expected_return
    FROM borrow_record br JOIN tool t ON br.tool_id=t.id ORDER BY br.id
'''):
    status_map = {'borrowed': '借用中', 'returned': '已归还', 'pending': '待审核'}
    count = f'×{r["borrow_count"]}' if r['borrow_count'] > 1 else ''
    print(f'  [#{r["id"]}] {r["tool"]}{count} | {r["person"]}({r["student_id"]}) | '
          f'{status_map.get(r["status"], r["status"])} | 借:{r["borrow_time"][:10]} 还:{r["expected_return"]}')

db.close()
