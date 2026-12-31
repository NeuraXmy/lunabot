"""停机后从仓库根目录运行 python src/plugins/record/migrate.py --replace。"""
import argparse
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
from contextlib import closing

import orjson

from codec import decode_content, encode_content


def repack(content):
    value = decode_content(content)
    packed = encode_content(value)
    if orjson.dumps(decode_content(packed)) != orjson.dumps(value):
        raise ValueError("消息内容校验失败")
    return packed


def rebuild(source: Path, target: Path):
    with closing(sqlite3.connect(target.as_uri(), uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS old", (source.as_uri() + "?mode=ro",))
        db.create_function("repack", 1, repack)
        with db:
            db.execute("BEGIN")
            if db.execute("PRAGMA old.journal_mode").fetchone() != ('delete',):
                raise RuntimeError("仅支持默认 DELETE 日志模式")
            schema = db.execute("""
                SELECT type, name, sql FROM old.sqlite_master
                WHERE name != 'sqlite_sequence' ORDER BY type DESC
            """).fetchall()
            print("正在逐条转换并校验消息和通知…", flush=True)
            # 按 type 降序先建表并写入数据，再统一创建索引。
            for kind, name, sql in schema:
                if kind == 'index':
                    db.execute(sql)
                    continue
                if kind != 'table' or not re.fullmatch(r'(msg|notice)_([0-9]+|None)', name):
                    raise ValueError(f"未知数据库对象 {name}")
                columns = [row[1] for row in db.execute(f"PRAGMA old.table_info({name})")]
                if columns[-1] != 'content':
                    raise ValueError(f"未知表结构 {name}")
                db.execute(sql)
                fields = ', '.join(columns[:-1])
                db.execute(f"INSERT INTO main.{name} SELECT {fields}, repack(content) FROM old.{name}")
                if db.execute(f"SELECT count(*) FROM main.{name}").fetchone() != db.execute(
                    f"SELECT count(*) FROM old.{name}"
                ).fetchone():
                    raise ValueError(f"记录数不符 {name}")
            db.execute("DELETE FROM main.sqlite_sequence")
            db.execute("INSERT INTO main.sqlite_sequence SELECT * FROM old.sqlite_sequence")
        print("正在检查新库完整性…", flush=True)
        if db.execute("PRAGMA main.integrity_check").fetchall() != [('ok',)]:
            raise ValueError("SQLite 完整性检查失败")


def check_idle(source):
    result = subprocess.run(['fuser', '-s', str(source)])
    if result.returncode != 1:
        raise RuntimeError("数据库仍在使用，请先停止 Bot 和其他读写进程")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', nargs='?', default='data/record/record.sqlite')
    parser.add_argument('--replace', action='store_true', required=True)
    args = parser.parse_args()
    source = Path(args.database).resolve(strict=True)
    backup = source.with_name(source.name + '.bak')
    if backup.exists():
        raise FileExistsError(backup)
    check_idle(source)
    before = source.stat()
    with tempfile.TemporaryDirectory(dir=source.parent) as folder:
        target = Path(folder) / 'new.sqlite'
        rebuild(source, target)
        check_idle(source)
        after = source.stat()
        if (before.st_ino, before.st_mtime_ns, before.st_size) != (after.st_ino, after.st_mtime_ns, after.st_size):
            raise RuntimeError("迁移中原库发生变化，取消替换")
        if target.stat().st_size >= before.st_size:
            raise RuntimeError("数据库没有变小，取消替换")
        target.chmod(before.st_mode)
        os.link(source, backup)
        os.replace(target, source)
        print(f"迁移完成 {before.st_size} -> {source.stat().st_size} 字节，原库保存在 {backup}")


if __name__ == '__main__':
    main()
