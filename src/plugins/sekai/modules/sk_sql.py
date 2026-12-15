from contextlib import closing
from datetime import datetime
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
from typing import List, Optional
import zipfile

from src.services.event_tracker.sql import (
    Ranking, RANKING_NAME_LEN_LIMIT, open_existing_db, ranking_db_lock, ranking_db_path,
)
from ...utils import run_in_pool
from ..common import logger


def _publish_archive(path: Path):
    zip_path = path.with_suffix('.db.zip')
    tmp_path = None
    try:
        # 关闭同一 inode 的其他 FD 也会释放进程持有的 SQLite 文件锁，留到删除源库后再关闭。
        with path.open('rb') as source:
            with tempfile.NamedTemporaryFile(
                dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp', delete=False,
            ) as tmp:
                tmp_path = Path(tmp.name)
                with zipfile.ZipFile(tmp, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
                    with zf.open(path.name, 'w', force_zip64=True) as member:
                        shutil.copyfileobj(source, member)
                tmp.flush()
                os.fsync(tmp.fileno())
            tmp_path.replace(zip_path)
            dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
            path.unlink()
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def _archive_database(path: Path) -> bool:
    if not path.is_file():
        return False

    with ranking_db_lock(path, archive=True) as locked:
        if not locked:
            logger.info(f"榜线数据库正在读写，稍后重试归档: {path}")
            return False
        if not path.is_file():
            return False

        logger.info(f"尝试归档数据库 {path} ...")
        stage = '打开数据库'
        try:
            with closing(open_existing_db(path, 'rw')) as conn:
                stage = '合并 WAL'
                if conn.execute('PRAGMA wal_checkpoint(TRUNCATE);').fetchone()[0] != 0:
                    logger.warning(f"WAL 检查点未完成，稍后重试归档: {path}")
                    return False

                stage = '切换日志模式'
                mode = conn.execute('PRAGMA journal_mode=DELETE;').fetchone()[0]
                if mode.lower() != 'delete':
                    logger.warning(f"无法切换日志模式（当前为 {mode}），稍后重试归档: {path}")
                    return False

                stage = '整理数据库'
                conn.execute('VACUUM;').close()
                stage = '获取 SQLite 独占锁'
                conn.execute('BEGIN EXCLUSIVE;').close()
                if any(path.with_suffix(suffix).exists() for suffix in ('.db-wal', '.db-shm')):
                    logger.warning(f"WAL 或 SHM 文件仍存在，稍后重试归档: {path}")
                    return False
                _publish_archive(path)
        except sqlite3.Error as e:
            logger.warning(f"归档榜线数据库 {path} 在「{stage}」阶段失败，稍后重试: {e}")
            return False

    logger.info(f"已归档并删除榜线数据库 {path}")
    return True


async def archive_database(region: str, event_id: int) -> bool:
    return await run_in_pool(_archive_database, ranking_db_path(region, event_id))


def _query_rows(path: Path, sql: str, args):
    if not path.is_file():
        return []
    with ranking_db_lock(path):
        if not path.is_file():
            return []
        with closing(open_existing_db(path, 'ro')) as conn:
            try:
                return conn.execute(sql, args).fetchall()
            except sqlite3.OperationalError as e:
                if str(e) == 'no such table: ranking':
                    return []
                raise


async def _query_rankings(region: str, event_id: int, sql: str, args=()) -> List[Ranking]:
    rows = await run_in_pool(_query_rows, ranking_db_path(region, event_id), sql, args)
    return [Ranking.from_row(row) for row in rows]


def query_update_time(region: str, event_id: int) -> Optional[datetime]:
    """检查表更新时间"""
    path = ranking_db_path(region, event_id)
    try:
        ts = path.stat().st_mtime
    except FileNotFoundError:
        return None
    try:
        wal = path.with_suffix('.db-wal').stat()
        if wal.st_size > 0:
            ts = max(ts, wal.st_mtime)
    except FileNotFoundError:
        pass
    return datetime.fromtimestamp(ts)


async def query_ranking(
    region: str,
    event_id: int,
    uid: str = None,
    name: str = None,
    rank: int = None,
    start_time: datetime = None,
    end_time: datetime = None,
    limit: int = None,
    order_by: str = None,
) -> List[Ranking]:
    sql = "SELECT * FROM ranking WHERE 1=1"
    args = []

    if uid is not None:
        sql += " AND uid = ?"
        args.append(uid)

    if name is not None:
        name = name[:RANKING_NAME_LEN_LIMIT]
        sql += " AND name = ?"
        args.append(name)

    if rank is not None:
        sql += " AND rank = ?"
        args.append(rank)

    if start_time is not None:
        sql += " AND ts >= ?"
        args.append(start_time.timestamp())

    if end_time is not None:
        sql += " AND ts <= ?"
        args.append(end_time.timestamp())

    if order_by is not None:
        sql += f" ORDER BY {order_by}"

    if limit is not None:
        sql += " LIMIT ?"
        args.append(limit)

    return await _query_rankings(region, event_id, sql, args)


async def query_latest_ranking(region: str, event_id: int, ranks: List[int] = None) -> List[Ranking]:
    if ranks:
        placeholders = ", ".join("?" for _ in ranks)
        sql = f"""
            SELECT * FROM (
                SELECT
                    *,
                    ROW_NUMBER() OVER (PARTITION BY rank ORDER BY ts DESC) as rn
                FROM ranking
                WHERE rank IN ({placeholders})
            )
            WHERE rn = 1
            ORDER BY rank
        """
        return await _query_rankings(region, event_id, sql, ranks)
    else:
        # 对于表中的每一个rank，找到最新的一条记录
        return await _query_rankings(region, event_id, """
            SELECT * FROM ranking WHERE id IN (
                SELECT MAX(id) FROM ranking GROUP BY rank
            ) ORDER BY rank
        """)


async def query_first_ranking_after(
    region: str,
    event_id: int,
    after_time: datetime,
    ranks: List[int] = None,
) -> List[Ranking]:
    if ranks:
        # 对于ranks中的每一个rank，找到第一条记录
        placeholders = ", ".join("?" for _ in ranks)
        sql = f"""
            SELECT * FROM (
                SELECT
                    *,
                    ROW_NUMBER() OVER (PARTITION BY rank ORDER BY ts ASC) as rn
                FROM ranking
                WHERE rank IN ({placeholders}) AND ts > ?
            )
            WHERE rn = 1
            ORDER BY rank
        """
        params = ranks + [after_time.timestamp()]
        return await _query_rankings(region, event_id, sql, params)
    else:
        # 对于表中的每一个rank，找到第一条记录
        return await _query_rankings(region, event_id, """
            SELECT * FROM ranking WHERE id IN (
                SELECT MIN(id) FROM ranking WHERE ts > ? GROUP BY rank
            ) ORDER BY rank
        """, (after_time.timestamp(),))


async def query_ranks_with_interval(region: str, event_id: int, ranks: list[int], sample_interval_seconds: int):
    """
    以一定间隔采样ranks的记录
    """
    if not ranks:
        return {}

    placeholders = ','.join('?' for _ in ranks)
    sql = f"""
        SELECT id, uid, name, score, rank, MIN(ts) as ts
        FROM ranking
        WHERE rank IN ({placeholders})
        GROUP BY rank, (ts / ?)
        ORDER BY ts ASC
    """
    args = list(ranks) + [sample_interval_seconds]
    return await _query_rankings(region, event_id, sql, args)
