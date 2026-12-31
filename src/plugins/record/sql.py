from ..utils import *
import aiosqlite
from .codec import encode_content, decode_content

config = Config('record')
logger = get_logger("Record")


DB_PATH = "data/record/record.sqlite"
MSG_TABLE_NAME  = "msg_{}"
NOTICE_TABLE_NAME = "notice_{}"

_conn: aiosqlite.Connection = None         # 连接
_created_table_group_ids = set()             # 是否创建过表


async def _ensure_msg_table_indexes(conn: aiosqlite.Connection, gid: int):
    """为群消息表创建时间相关索引（IF NOT EXISTS，兼容已存在的旧表）。"""
    table = MSG_TABLE_NAME.format(gid)
    await conn.execute(
        f"CREATE INDEX IF NOT EXISTS idx_{table}_time ON {table}(time)"
    )
    await conn.execute(
        f"CREATE INDEX IF NOT EXISTS idx_{table}_user_time ON {table}(user_id, time)"
    )

async def _ensure_notice_table_indexes(conn: aiosqlite.Connection, gid: int):
    table = NOTICE_TABLE_NAME.format(gid)
    await conn.execute(
        f"CREATE INDEX IF NOT EXISTS idx_{table}_time ON {table}(time)"
    )


# 获得连接 
async def get_conn(group_id: int | list[int]):
    global _conn, _created_table_group_ids
    if _conn is None:
        create_parent_folder(DB_PATH)
        _conn = await aiosqlite.connect(DB_PATH)
        logger.info(f"连接sqlite数据库 {DB_PATH} 成功")

    # 创建表
    table_created = False
    if isinstance(group_id, int):
        group_id = [group_id]
    for gid in group_id:
        if gid not in _created_table_group_ids:

            await _conn.execute(f"""
                CREATE TABLE IF NOT EXISTS {MSG_TABLE_NAME.format(gid)} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    time INTEGER,
                    msg_id INTEGER,
                    user_id INTEGER,
                    nickname TEXT,
                    content TEXT
                )
            """)
            await _ensure_msg_table_indexes(_conn, gid)

            await _conn.execute(f"""
                CREATE TABLE IF NOT EXISTS {NOTICE_TABLE_NAME.format(gid)} (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    time INTEGER,
                    notice_type TEXT,
                    content TEXT
                )
            """)
            await _ensure_notice_table_indexes(_conn, gid)

            _created_table_group_ids.add(gid)
            table_created = True
    if table_created:
        await _conn.commit()

    return _conn


# 插入到消息表
async def insert_msg(group_id, time: datetime, msg_id: int, user_id: int, nickname: str, msg: dict):
    time = time.timestamp()
    content = encode_content(msg)

    conn = await get_conn(group_id)
    insert_query = f'''
        INSERT INTO {MSG_TABLE_NAME.format(group_id)} (time, msg_id, user_id, nickname, content)
        VALUES (?, ?, ?, ?, ?)
    '''
    await conn.execute(insert_query, (time, msg_id, user_id, nickname, content))
    await conn.commit()
    logger.debug(f"插入消息 {msg_id} 到 {MSG_TABLE_NAME.format(group_id)} 表")

# 插入多条消息到消息表
async def insert_msgs(msgs: list):
    group_id_msgs = {}
    for msg in msgs:
        group_id = msg['group_id']
        group_id_msgs.setdefault(group_id, []).append(msg)
    
    conn = await get_conn(list(group_id_msgs.keys()))

    for group_id, group_msgs in group_id_msgs.items():
        insert_query = f'''
            INSERT INTO {MSG_TABLE_NAME.format(group_id)} (time, msg_id, user_id, nickname, content)
            VALUES (?, ?, ?, ?, ?)
        '''
        values = []
        for msg in group_msgs:
            time = msg['time'].timestamp()
            msg_id = msg['msg_id']
            user_id = msg['user_id']
            nickname = msg['nickname']
            content = encode_content(msg['msg'])
            values.append((time, msg_id, user_id, nickname, content))
        await conn.executemany(insert_query, values)

    await conn.commit()


# 消息表row转换为返回值
def msg_row_to_ret(row):
    return {
        "id": row[0],
        "time": datetime.fromtimestamp(row[1]),
        "msg_id": row[2],
        "user_id": row[3],
        "nickname": row[4],
        "msg": decode_content(row[5])
    }

# 获取消息表中的所有消息
async def query_all_msg(group_id: int):
    conn = await get_conn(group_id)
    query = f'''
        SELECT * FROM {MSG_TABLE_NAME.format(group_id)}
    '''
    cursor = await conn.execute(query)
    rows = await cursor.fetchall()
    await cursor.close()
    logger.debug(f"获取 {MSG_TABLE_NAME.format(group_id)} 表中的所有消息 {len(rows)} 条")
    return [msg_row_to_ret(row) for row in rows]

# 按时间范围获取消息表中的消息 None则不限制
async def query_msg_by_range(group_id: int, start_time: datetime, end_time: datetime):
    if start_time is None: start_time = datetime.fromtimestamp(0)
    if end_time is None: end_time = datetime.fromtimestamp(9999999999)
    conn = await get_conn(group_id)
    query = f'''
        SELECT * FROM {MSG_TABLE_NAME.format(group_id)}
        WHERE time >= ? AND time <= ?
    '''
    cursor = await conn.execute(query, (start_time.timestamp(), end_time.timestamp()))
    rows = await cursor.fetchall()
    await cursor.close()
    logger.debug(f"获取 {MSG_TABLE_NAME.format(group_id)} 表中的 从 {start_time} 到 {end_time} 的消息 {len(rows)} 条")
    return [msg_row_to_ret(row) for row in rows]

# 获取最近的若干条消息
async def query_recent_msg(group_id: int, limit: int):
    conn = await get_conn(group_id)
    query = f'''
        SELECT * FROM {MSG_TABLE_NAME.format(group_id)}
        ORDER BY time DESC
        LIMIT ?
    '''
    cursor = await conn.execute(query, (limit,))
    rows = await cursor.fetchall()
    await cursor.close()
    logger.debug(f"获取 {MSG_TABLE_NAME.format(group_id)} 表中的 最近 {limit} 条消息 {len(rows)} 条")
    return [msg_row_to_ret(row) for row in rows]

# 按时间范围计数
async def query_msg_count(group_id: int, start_time: datetime, end_time: datetime, user_id: int=None):
    if start_time is None: start_time = datetime.fromtimestamp(0)
    if end_time is None: end_time = datetime.fromtimestamp(9999999999)
    conn = await get_conn(group_id)
    if user_id is None:
        query = f'''
            SELECT COUNT(*) FROM {MSG_TABLE_NAME.format(group_id)}
            WHERE time >= ? AND time <= ?
        '''
        cursor = await conn.execute(query, (start_time.timestamp(), end_time.timestamp()))
    else:
        query = f'''
            SELECT COUNT(*) FROM {MSG_TABLE_NAME.format(group_id)}
            WHERE time >= ? AND time <= ? AND user_id = ?
        '''
        cursor = await conn.execute(query, (start_time.timestamp(), end_time.timestamp(), user_id))
    rows = await cursor.fetchall()
    await cursor.close()
    logger.debug(f"获取 {MSG_TABLE_NAME.format(group_id)} 表中的 从 {start_time} 到 {end_time} 的消息数")
    return rows[0][0]

# 按用户名获取消息表中的消息
async def query_msg_by_user_id(group_id: int, user_id: int):
    conn = await get_conn(group_id)
    query = f'''
        SELECT * FROM {MSG_TABLE_NAME.format(group_id)}
        WHERE user_id = ?
    '''
    cursor = await conn.execute(query, (user_id,))
    rows = await cursor.fetchall()
    await cursor.close()
    logger.debug(f"获取 {MSG_TABLE_NAME.format(group_id)} 表中的 用户 {user_id} 的消息 {len(rows)} 条")
    return [msg_row_to_ret(row) for row in rows]

# 获取指定时间之前的若干条消息
async def query_msg_before(group_id: int, time: datetime, limit: int):
    conn = await get_conn(group_id)
    query = f'''
        SELECT * FROM {MSG_TABLE_NAME.format(group_id)}
        WHERE time <= ?
        ORDER BY time DESC
        LIMIT ?
    '''
    cursor = await conn.execute(query, (time.timestamp(), limit))
    rows = await cursor.fetchall()
    await cursor.close()
    logger.debug(f"获取 {MSG_TABLE_NAME.format(group_id)} 表中的 时间在 {time} 之前的 {limit} 条消息 {len(rows)} 条")
    return [msg_row_to_ret(row) for row in rows]


# 插入到通知表
async def insert_notice(group_id: int, time: datetime, notice_type: str, content: dict):
    time = time.timestamp()
    content = encode_content(content)
    conn = await get_conn(group_id)
    await conn.execute(f"""
        INSERT INTO {NOTICE_TABLE_NAME.format(group_id)} (time, notice_type, content)
        VALUES (?, ?, ?)
    """, (time, notice_type, content))
    await conn.commit()
    logger.debug(f"插入通知 {notice_type} 到 {NOTICE_TABLE_NAME.format(group_id)} 表")

# 插入多条通知到通知表
async def insert_notices(notices: list):
    for notice in notices:
        if isinstance(notice['time'], datetime):
            notice['time'] = notice['time'].timestamp()
    group_id_notices = {}
    for notice in notices:
        group_id = notice['group_id']
        group_id_notices.setdefault(group_id, []).append(notice)
    conn = await get_conn(list(group_id_notices.keys()))
    for group_id, notices in group_id_notices.items():
        insert_query = f'''
            INSERT INTO {NOTICE_TABLE_NAME.format(group_id)} (time, notice_type, content)
            VALUES (?, ?, ?)
        '''
        values = []
        for notice in notices:
            time = notice['time']
            notice_type = notice['notice_type']
            content = encode_content(notice['content'])
            values.append((time, notice_type, content))
        await conn.executemany(insert_query, values)
    await conn.commit()
    logger.debug(f"插入来自 {len(notices)} 个群的 {len(notices)} 条通知")


# 通知表row转换为返回值
def notice_row_to_ret(row):
    return {
        "id": row[0],
        "time": datetime.fromtimestamp(row[1]),
        "notice_type": row[2],
        "content": decode_content(row[3])
    }

# 获取通知表中的所有通知
async def query_all_notice(group_id: int):
    conn = await get_conn(group_id)
    query = f'''
        SELECT * FROM {NOTICE_TABLE_NAME.format(group_id)}
    '''
    cursor = await conn.execute(query)
    rows = await cursor.fetchall()
    await cursor.close()
    logger.debug(f"获取 {NOTICE_TABLE_NAME.format(group_id)} 表中的所有通知 {len(rows)} 条")
    return [notice_row_to_ret(row) for row in rows]

# 按时间范围获取通知表中的通知，None则不限制
async def query_notice_by_range(group_id: int, start_time: datetime, end_time: datetime):
    if start_time is None: start_time = datetime.fromtimestamp(0)
    if end_time is None: end_time = datetime.fromtimestamp(9999999999)
    conn = await get_conn(group_id)
    query = f'''
        SELECT * FROM {NOTICE_TABLE_NAME.format(group_id)}
        WHERE time >= ? AND time <= ?
    '''
    cursor = await conn.execute(query, (start_time.timestamp(), end_time.timestamp()))
    rows = await cursor.fetchall()
    await cursor.close()
    logger.debug(f"获取 {NOTICE_TABLE_NAME.format(group_id)} 表中的 从 {start_time} 到 {end_time} 的通知 {len(rows)} 条")
    return [notice_row_to_ret(row) for row in rows]

# 获取最近的若干条通知
async def query_recent_notice(group_id: int, limit: int):
    conn = await get_conn(group_id)
    query = f'''
        SELECT * FROM {NOTICE_TABLE_NAME.format(group_id)}
        ORDER BY time DESC
        LIMIT ?
    '''
    cursor = await conn.execute(query, (limit,))
    rows = await cursor.fetchall()
    await cursor.close()
    logger.debug(f"获取 {NOTICE_TABLE_NAME.format(group_id)} 表中的 最近 {limit} 条通知 {len(rows)} 条")
    return [notice_row_to_ret(row) for row in rows]