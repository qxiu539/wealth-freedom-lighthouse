"""钱迹CSV → 财富自由指南灯 SQLite 导入脚本

用法:
    python backend/import_qianji.py [csv文件路径]

导入后启动 ./run.sh 即可看到方格效果。

注意: 会清空现有交易数据，重新灌入。
"""
import csv
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "ledger.db"


def prompt_birth_date() -> str:
    while True:
        raw = input("你的生日 (YYYY-MM-DD): ").strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
            try:
                datetime.strptime(raw, "%Y-%m-%d")
                return raw
            except ValueError:
                pass
        print("  格式不对，例如 2005-03-21")


def prompt_target_age() -> int:
    while True:
        raw = input("目标年龄 (默认 80): ").strip()
        if raw == "":
            return 80
        if raw.isdigit() and 1 <= int(raw) <= 150:
            return int(raw)
        print("  请输入 1-150 之间的整数")


def prompt_initial_assets() -> float:
    while True:
        raw = input("记账开始前的存款余额，没有填 0 (元): ").strip()
        if raw == "":
            return 0.0
        try:
            val = float(raw)
            if val >= 0:
                return val
        except ValueError:
            pass
        print("  请输入非负数字")


def prompt_csv_path() -> Path:
    while True:
        raw = input("钱迹CSV文件路径: ").strip().strip("'\"")
        p = Path(raw).expanduser()
        if p.exists():
            return p
        print(f"  找不到文件: {p}")


def main():
    print("=== 钱迹 → 财富自由指南灯 导入工具 ===\n")

    # CSV路径：命令行参数 > 交互输入
    if len(sys.argv) > 1:
        csv_path = Path(sys.argv[1])
        if not csv_path.exists():
            print(f"找不到CSV: {csv_path}")
            sys.exit(1)
    else:
        csv_path = prompt_csv_path()

    birth_date = prompt_birth_date()
    target_age = prompt_target_age()
    initial_assets = prompt_initial_assets()
    use_initial_assets = initial_assets > 0

    print(f"\n读取: {csv_path}")

    # 解析CSV
    records = []
    skipped = 0
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            typ = row["类型"]
            # 只导入收入和支出，跳过转账/退款/报销记录
            if typ == "收入":
                tx_type = "income"
            elif typ == "支出":
                tx_type = "expense"
            elif typ == "退款":
                # 退款视为收入（钱回来了）
                tx_type = "income"
            else:
                skipped += 1
                continue

            amount = float(row["金额"])
            if amount <= 0:
                skipped += 1
                continue

            occurred_on = row["时间"][:10]  # YYYY-MM-DD
            category = row["分类"]
            sub_cat = row["二级分类"]
            note_parts = [category]
            if sub_cat:
                note_parts.append(sub_cat)
            raw_note = row.get("备注", "")
            if raw_note:
                note_parts.append(raw_note)
            note = " · ".join(note_parts)

            records.append((occurred_on, tx_type, amount, note))

    print(f"有效记录: {len(records)} 条, 跳过(转账等): {skipped} 条")

    # 写入数据库
    DB_PATH.parent.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")

    # 建表（如果不存在）
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS settings (
      id INTEGER PRIMARY KEY CHECK (id = 1),
      birth_date TEXT NOT NULL,
      target_age INTEGER NOT NULL DEFAULT 80,
      currency TEXT DEFAULT 'CNY',
      show_past INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS transactions (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      occurred_on TEXT NOT NULL,
      type TEXT NOT NULL CHECK (type IN ('income','expense')),
      amount REAL NOT NULL CHECK (amount > 0),
      note TEXT DEFAULT '',
      created_at TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_tx_date ON transactions(occurred_on);
    """)

    # 添加可能缺失的列
    cols = [r[1] for r in conn.execute("PRAGMA table_info(settings)").fetchall()]
    for col, default in [
        ("show_past", "INTEGER NOT NULL DEFAULT 0"),
        ("initial_assets", "REAL NOT NULL DEFAULT 0"),
        ("use_initial_assets", "INTEGER NOT NULL DEFAULT 0"),
        ("tracking_days_override", "INTEGER NOT NULL DEFAULT 0"),
        ("avg_daily_expense_override", "REAL NOT NULL DEFAULT 0"),
    ]:
        if col not in cols:
            conn.execute(f"ALTER TABLE settings ADD COLUMN {col} {default}")

    # 清空旧数据
    conn.execute("DELETE FROM transactions")
    conn.execute("DELETE FROM settings")

    # 写入设置
    now = datetime.now().isoformat()
    conn.execute(
        """INSERT INTO settings
           (id, birth_date, target_age, currency, show_past,
            use_initial_assets, initial_assets,
            tracking_days_override, avg_daily_expense_override, created_at)
           VALUES (1, ?, ?, 'CNY', 0, ?, ?, 0, 0, ?)""",
        (birth_date, target_age, int(use_initial_assets), initial_assets, now),
    )

    # 批量插入交易
    conn.executemany(
        "INSERT INTO transactions (occurred_on, type, amount, note, created_at) VALUES (?, ?, ?, ?, ?)",
        [(r[0], r[1], r[2], r[3], now) for r in records],
    )
    conn.commit()

    # 验证
    total_income = conn.execute("SELECT SUM(amount) FROM transactions WHERE type='income'").fetchone()[0] or 0
    total_expense = conn.execute("SELECT SUM(amount) FROM transactions WHERE type='expense'").fetchone()[0] or 0
    count = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]

    print(f"\n导入完成!")
    print(f"  数据库: {DB_PATH}")
    print(f"  交易数: {count}")
    print(f"  总收入: ¥{total_income:.2f}")
    print(f"  总支出: ¥{total_expense:.2f}")
    print(f"  净储蓄: ¥{total_income - total_expense:.2f}")
    print(f"\n设置:")
    print(f"  生日: {birth_date}")
    print(f"  目标年龄: {target_age}")
    print(f"  起始资产: ¥{initial_assets}")
    print(f"\n现在运行 ./run.sh 打开浏览器查看方格效果。")

    conn.close()


if __name__ == "__main__":
    main()
