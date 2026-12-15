import asyncio
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
import fcntl
from pathlib import Path
import sqlite3
from typing import Optional

RANKING_NAME_LEN_LIMIT = 32
DB_PATH = "data/sekai/db/sk_{region}/{event_id}_ranking.db"


def ranking_db_path(region: str, event_id: int) -> Path:
    return Path(DB_PATH.format(region=region, event_id=event_id))


@contextmanager
def ranking_db_lock(path: Path, *, archive: bool = False):
    """读写可并行；归档独占同一库直至 ZIP 发布并删除源库。"""
    # 锁文件必须保留，删除后重新创建会让不同进程锁住不同的 inode。
    with path.with_suffix('.db.lock').open('ab') as lock_file:
        mode = (fcntl.LOCK_EX | fcntl.LOCK_NB) if archive else fcntl.LOCK_SH
        try:
            fcntl.flock(lock_file, mode)
        except BlockingIOError:
            if not archive:
                raise
            yield False
        else:
            yield True


def open_existing_db(path: Path, mode: str) -> sqlite3.Connection:
    return sqlite3.connect(f'{path.resolve().as_uri()}?mode={mode}', uri=True)


def _insert_rankings(path: Path, rankings: list['Ranking'], record_until: datetime) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    with ranking_db_lock(path):
        if datetime.now() > record_until:
            return False
        _write_rankings(path, rankings)
        return True


def _write_rankings(path: Path, rankings: list['Ranking']):
    with closing(sqlite3.connect(path)) as conn:
        conn.execute('PRAGMA journal_mode=WAL;').close()
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS ranking (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                uid TEXT,
                name TEXT,
                score INTEGER,
                rank INTEGER,
                ts INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_ranking_rank_ts ON ranking (rank, ts);
            CREATE INDEX IF NOT EXISTS idx_ranking_uid ON ranking (uid);
        """)
        with conn:
            conn.executemany("""
                INSERT INTO ranking (uid, name, score, rank, ts) VALUES (?, ?, ?, ?, ?)
            """, (
                (r.uid, r.name[:RANKING_NAME_LEN_LIMIT], r.score, r.rank, r.time.timestamp())
                for r in rankings
            ))


@dataclass
class Ranking:
    uid: str
    name: str
    score: int
    rank: int
    time: datetime
    id: Optional[int] = None

    @classmethod
    def from_row(cls, row):
        return cls(
            id=row[0],
            uid=row[1],
            name=row[2],
            score=row[3],
            rank=row[4],
            time=datetime.fromtimestamp(row[5])
        )
    
    @classmethod
    def from_sk(cls, data: dict, time: datetime = None):
        return cls(
            uid=data["userId"],
            name=data["name"],
            score=data["score"],
            rank=data["rank"],
            time=time or datetime.now(),
        )


async def insert_rankings(
    region: str, event_id: int, rankings: list[Ranking], record_until: datetime,
) -> bool:
    return await asyncio.to_thread(_insert_rankings, ranking_db_path(region, event_id), rankings, record_until)

