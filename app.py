import os
from flask import Flask, jsonify, request
from flask_cors import CORS
import pymysql

app = Flask(__name__)
# 明确为所有 /api/* 开启跨域，避免异常时浏览器只看到“缺少 CORS 头”
CORS(app, resources={r"/api/*": {"origins": "*"}})

# 简单密码验证
PASSWORD = "ewq123ewq"  # 默认密码，可修改

def get_db_connection():
    return pymysql.connect(
        host='localhost',
        port=3306,
        user='root',
        password='ewq123ewq',
        database='knowledge_base',
        cursorclass=pymysql.cursors.DictCursor
    )

# 密码验证接口
@app.route('/api/verify', methods=['POST'])
def verify_password():
    data = request.json
    pwd = data.get('password', '')
    if pwd == PASSWORD:
        return jsonify({'success': True})
    return jsonify({'success': False}), 401

# 修改密码接口
@app.route('/api/password', methods=['PUT'])
def update_password():
    global PASSWORD
    data = request.json
    new_pwd = data.get('password', '')
    if new_pwd:
        PASSWORD = new_pwd
        return jsonify({'success': True})
    return jsonify({'error': '密码不能为空'}), 400

@app.route('/api/notes', methods=['GET'])
def get_notes():
    category = request.args.get('category')
    keyword = request.args.get('keyword', '')
    page = int(request.args.get('page', 0))
    size = int(request.args.get('size', 10))
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # 先尝试 FULLTEXT；如果数据库还未创建 FULLTEXT 索引，会抛错并回退到 LIKE
            fulltext_supported = bool(keyword)
            
            # 构建 WHERE + 参数（FULLTEXT 版本）
            def build_query(where_clause, params):
                count_sql = f"SELECT COUNT(*) as total FROM notes WHERE {where_clause}"
                cursor.execute(count_sql, params)
                total = cursor.fetchone()['total']

                offset = page * size
                sql = f"""
                    SELECT id, category, title,
                           CASE
                             WHEN CHAR_LENGTH(content) > 200 THEN CONCAT(SUBSTRING(content, 1, 200), '...')
                             ELSE content
                           END as summary,
                           tags, source,
                           DATE_FORMAT(created_at, '%%Y-%%m-%%d %%H:%%i:%%s') as createdAt,
                           DATE_FORMAT(updated_at, '%%Y-%%m-%%d %%H:%%i:%%s') as updatedAt
                    FROM notes
                    WHERE {where_clause}
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s OFFSET %s
                """
                cursor.execute(sql, params + [size, offset])
                notes = cursor.fetchall()
                return total, notes

            conditions = []
            params = []
            if category:
                conditions.append("category = %s")
                params.append(category)

            if keyword:
                conditions.append("MATCH(title, content) AGAINST (%s IN NATURAL LANGUAGE MODE)")
                params.append(keyword)

            where_clause = " AND ".join(conditions) if conditions else "1=1"

            try:
                total, notes = build_query(where_clause, params)
            except pymysql.MySQLError:
                # FULLTEXT 索引未建好等情况会导致这里失败，回退到 LIKE，避免 500
                conditions = []
                params = []
                if category:
                    conditions.append("category = %s")
                    params.append(category)
                if keyword:
                    conditions.append("(title LIKE %s OR content LIKE %s)")
                    params.extend([f'%{keyword}%', f'%{keyword}%'])

                where_clause = " AND ".join(conditions) if conditions else "1=1"
                total, notes = build_query(where_clause, params)
            
            return jsonify({
                'content': notes,
                'total': total,
                'page': page,
                'size': size,
                'totalPages': (total + size - 1) // size
            })
    finally:
        conn.close()

@app.route('/api/notes/recent-updates', methods=['GET'])
def recent_updates():
    limit = int(request.args.get('limit', 10))
    limit = max(1, min(limit, 50))

    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT id, category, title,
                       CASE
                         WHEN CHAR_LENGTH(content) > 200 THEN CONCAT(SUBSTRING(content, 1, 200), '...')
                         ELSE content
                       END as summary,
                       tags, source,
                       DATE_FORMAT(created_at, '%%Y-%%m-%%d %%H:%%i:%%s') as createdAt,
                       DATE_FORMAT(updated_at, '%%Y-%%m-%%d %%H:%%i:%%s') as updatedAt
                FROM notes
                ORDER BY updated_at DESC, id DESC
                LIMIT %s
            """, (limit,))
            notes = cursor.fetchall()

            return jsonify({'content': notes})
    finally:
        conn.close()

@app.route('/api/notes/<int:note_id>', methods=['GET'])
def get_note(note_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                SELECT id, category, title, content, tags, source,
                       DATE_FORMAT(created_at, '%%Y-%%m-%%d %%H:%%i:%%s') as createdAt,
                       DATE_FORMAT(updated_at, '%%Y-%%m-%%d %%H:%%i:%%s') as updatedAt
                FROM notes WHERE id = %s
            """, (note_id,))
            note = cursor.fetchone()
            if note:
                return jsonify(note)
            return jsonify({'error': 'Not found'}), 404
    finally:
        conn.close()

# 新增笔记
@app.route('/api/notes', methods=['POST'])
def create_note():
    data = request.json
    tags = data.get('tags', '')
    
    # 自动添加新关键字到数据库
    if tags:
        tag_list = [t.strip() for t in tags.split(',') if t.strip()]
        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                for keyword in tag_list:
                    cursor.execute("SELECT id FROM keywords WHERE keyword = %s", (keyword,))
                    if not cursor.fetchone():
                        cursor.execute("INSERT INTO keywords (keyword) VALUES (%s)", (keyword,))
                conn.commit()
        finally:
            conn.close()
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                INSERT INTO notes (category, title, content, tags, source)
                VALUES (%s, %s, %s, %s, %s)
            """, (data.get('category'), data.get('title'), data.get('content'), 
                  tags, data.get('source', 'manual')))
            conn.commit()
            return jsonify({'success': True, 'id': cursor.lastrowid})
    finally:
        conn.close()

# 更新笔记
@app.route('/api/notes/<int:note_id>', methods=['PUT'])
def update_note(note_id):
    data = request.json
    tags = data.get('tags', '')
    
    # 自动添加新关键字到数据库
    if tags:
        tag_list = [t.strip() for t in tags.split(',') if t.strip()]
        conn = get_db_connection()
        try:
            with conn.cursor() as cursor:
                for keyword in tag_list:
                    cursor.execute("SELECT id FROM keywords WHERE keyword = %s", (keyword,))
                    if not cursor.fetchone():
                        cursor.execute("INSERT INTO keywords (keyword) VALUES (%s)", (keyword,))
                conn.commit()
        finally:
            conn.close()
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("""
                UPDATE notes 
                SET category=%s, title=%s, content=%s, tags=%s
                WHERE id=%s
            """, (data.get('category'), data.get('title'), data.get('content'), 
                  tags, note_id))
            conn.commit()
            if cursor.rowcount > 0:
                return jsonify({'success': True})
            return jsonify({'error': 'Not found'}), 404
    finally:
        conn.close()

# 删除笔记
@app.route('/api/notes/<int:note_id>', methods=['DELETE'])
def delete_note(note_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("DELETE FROM notes WHERE id = %s", (note_id,))
            conn.commit()
            if cursor.rowcount > 0:
                return jsonify({'success': True})
            return jsonify({'error': 'Not found'}), 404
    finally:
        conn.close()

@app.route('/api/categories', methods=['GET'])
def get_categories():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id, name, description FROM categories")
            categories = cursor.fetchall()
            return jsonify(categories)
    finally:
        conn.close()

# 获取所有关键字
@app.route('/api/keywords', methods=['GET'])
def get_keywords():
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute("SELECT id, keyword FROM keywords ORDER BY keyword")
            keywords = cursor.fetchall()
            return jsonify(keywords)
    finally:
        conn.close()

# 新增关键字（如果不存在）
@app.route('/api/keywords', methods=['POST'])
def create_keyword():
    data = request.json
    keyword = data.get('keyword', '').strip()
    if not keyword:
        return jsonify({'error': '关键字不能为空'}), 400
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            # 检查是否已存在
            cursor.execute("SELECT id FROM keywords WHERE keyword = %s", (keyword,))
            existing = cursor.fetchone()
            if existing:
                return jsonify({'success': True, 'id': existing['id'], 'existing': True})
            
            # 插入新关键字
            cursor.execute("INSERT INTO keywords (keyword) VALUES (%s)", (keyword,))
            conn.commit()
            return jsonify({'success': True, 'id': cursor.lastrowid, 'existing': False})
    finally:
        conn.close()

# 批量新增关键字
@app.route('/api/keywords/batch', methods=['POST'])
def create_keywords_batch():
    data = request.json
    tags = data.get('tags', '')
    if not tags:
        return jsonify({'success': True, 'added': []})
    
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            tag_list = [t.strip() for t in tags.split(',') if t.strip()]
            added = []
            for keyword in tag_list:
                cursor.execute("SELECT id FROM keywords WHERE keyword = %s", (keyword,))
                existing = cursor.fetchone()
                if existing:
                    continue
                cursor.execute("INSERT INTO keywords (keyword) VALUES (%s)", (keyword,))
                added.append(keyword)
            
            conn.commit()
            return jsonify({'success': True, 'added': added})
    finally:
        conn.close()

if __name__ == '__main__':
    print("🚀 后端服务启动: http://localhost:8080")
    print(f"🔐 登录密码: {PASSWORD}")
    app.run(host='0.0.0.0', port=8080, debug=True)