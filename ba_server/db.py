"""
db.py - ローカルゲームデータベース (SQLite)

アカウント情報、所持アイテム、キャラなどをファイルに永続化します。
シンプルな辞書アクセスを提供してハンドラ実装をシンプルに保ちます。
"""

import sqlite3
import json
import os
from typing import Optional

from models import (
    make_account_db, make_currency_db, make_character_db,
    make_item_db, make_cafe_db, make_mail_db, make_echelon_db,
    make_raid_lobby_db, make_arena_player_info, now_iso,
)

_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ba_server.db")
_conn: Optional[sqlite3.Connection] = None


def get_conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(_DB_PATH, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _init_schema(_conn)
    return _conn


def _init_schema(conn: sqlite3.Connection):
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS accounts (
            id      INTEGER PRIMARY KEY AUTOINCREMENT,
            yostar_uid TEXT UNIQUE,
            data    TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS currencies (
            account_id  INTEGER PRIMARY KEY,
            data        TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS characters (
            server_id   INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id  INTEGER NOT NULL,
            unique_id   INTEGER NOT NULL,
            data        TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS items (
            server_id   INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id  INTEGER NOT NULL,
            unique_id   INTEGER NOT NULL,
            data        TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS equipment (
            server_id   INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id  INTEGER NOT NULL,
            unique_id   INTEGER NOT NULL,
            data        TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS echelons (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id  INTEGER NOT NULL,
            echelon_type INTEGER NOT NULL,
            data        TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS cafes (
            cafe_server_id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id  INTEGER NOT NULL,
            cafe_id     INTEGER NOT NULL,
            data        TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS furniture (
            server_id   INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id  INTEGER NOT NULL,
            cafe_id     INTEGER NOT NULL,
            data        TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS mails (
            mail_id     INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id  INTEGER NOT NULL,
            received    INTEGER NOT NULL DEFAULT 0,
            data        TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS raid_lobby (
            account_id  INTEGER PRIMARY KEY,
            data        TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS arena (
            account_id  INTEGER PRIMARY KEY,
            data        TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tutorials (
            account_id  INTEGER PRIMARY KEY,
            ids         TEXT NOT NULL DEFAULT '[]'
        );
        CREATE TABLE IF NOT EXISTS stage_history (
            account_id  INTEGER NOT NULL,
            stage_id    INTEGER NOT NULL,
            data        TEXT NOT NULL,
            PRIMARY KEY (account_id, stage_id)
        );
        CREATE TABLE IF NOT EXISTS chapter_clear_rewards (
            account_id  INTEGER NOT NULL,
            chapter_id  INTEGER NOT NULL,
            data        TEXT NOT NULL,
            PRIMARY KEY (account_id, chapter_id)
        );
        CREATE TABLE IF NOT EXISTS scenario_history (
            account_id   INTEGER NOT NULL,
            scenario_id  INTEGER NOT NULL,
            data         TEXT NOT NULL,
            PRIMARY KEY (account_id, scenario_id)
        );
        CREATE TABLE IF NOT EXISTS scenario_group_history (
            account_id  INTEGER NOT NULL,
            group_id    INTEGER NOT NULL,
            data        TEXT NOT NULL,
            PRIMARY KEY (account_id, group_id)
        );
        CREATE TABLE IF NOT EXISTS momotalk_outlines (
            account_id  INTEGER NOT NULL,
            char_db_id  INTEGER NOT NULL,
            data        TEXT NOT NULL,
            PRIMARY KEY (account_id, char_db_id)
        );
        CREATE TABLE IF NOT EXISTS momotalk_choices (
            account_id  INTEGER NOT NULL,
            char_db_id  INTEGER NOT NULL,
            group_id    INTEGER NOT NULL,
            data        TEXT NOT NULL,
            PRIMARY KEY (account_id, char_db_id, group_id)
        );
        CREATE TABLE IF NOT EXISTS attendance_history (
            account_id          INTEGER NOT NULL,
            book_unique_id      INTEGER NOT NULL,
            step                INTEGER NOT NULL,
            data                TEXT NOT NULL,
            PRIMARY KEY (account_id, book_unique_id, step)
        );
        CREATE TABLE IF NOT EXISTS craft_progress (
            account_id  INTEGER PRIMARY KEY,
            data        TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS eliminate_raid_lobby (
            account_id  INTEGER PRIMARY KEY,
            data        TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS weapons (
            server_id   INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id  INTEGER NOT NULL,
            unique_id   INTEGER NOT NULL,
            bound_character_server_id INTEGER NOT NULL,
            data        TEXT NOT NULL,
            UNIQUE(account_id, bound_character_server_id)
        );
        CREATE TABLE IF NOT EXISTS memory_lobbies (
            account_id  INTEGER NOT NULL,
            unique_id   INTEGER NOT NULL,
            PRIMARY KEY (account_id, unique_id)
        );
    """)
    conn.commit()


# ─────────────────────────────────────────────
#  Account
# ─────────────────────────────────────────────
def create_account(yostar_uid: str, nickname: str = "Sensei") -> dict:
    conn = get_conn()
    c = conn.cursor()
    # アカウント行を仮挿入して auto id を取得
    c.execute("INSERT INTO accounts (yostar_uid, data) VALUES (?, ?)",
              (str(yostar_uid), "{}"))
    account_id = c.lastrowid
    account = make_account_db(account_id, nickname)
    c.execute("UPDATE accounts SET data = ? WHERE id = ?",
              (json.dumps(account), account_id))

    # デフォルトデータ一括生成
    _init_account_data(conn, c, account_id)
    conn.commit()
    return account


def _init_account_data(conn: sqlite3.Connection, c: sqlite3.Cursor, account_id: int):
    """新規アカウントの初期データを生成。ダンプから全キャラ・全アイテムを取り込む。"""
    import static_data

    # Currency
    currency = make_currency_db(account_id)
    c.execute("INSERT INTO currencies (account_id, data) VALUES (?, ?)",
              (account_id, json.dumps(currency)))

    # Characters — ダンプの全キャラを StarGrade=5 / Level=90 で追加
    try:
        dump_chars = static_data.dump_characters()
    except Exception:
        dump_chars = []
    if dump_chars:
        for dc in dump_chars:
            uid = dc["UniqueId"]
            c.execute("INSERT INTO characters (account_id, unique_id, data) VALUES (?, ?, ?)",
                      (account_id, uid, "{}"))
            char_id = c.lastrowid
            char_data = {
                "AccountServerId": account_id,
                "ServerId": char_id,
                "UniqueId": uid,
                "Type": dc.get("Type", 1),
                "StarGrade": 5,
                "Level": 90,
                "Exp": 0,
                "FavorRank": 20,
                "FavorExp": 0,
                "PublicSkillLevel": 10,
                "ExSkillLevel": 5,
                "PassiveSkillLevel": 10,
                "ExtraPassiveSkillLevel": 10,
                "LeaderSkillLevel": 1,
                "IsNew": False,
                "IsLocked": False,
                "IsFavorite": False,
                "EquipmentServerIds": [0, 0, 0],
                "PotentialStats": {"1": 0, "2": 0, "3": 0},
                "CostumeUniqueId": 0,
            }
            c.execute("UPDATE characters SET data = ? WHERE server_id = ?",
                      (json.dumps(char_data), char_id))
    else:
        # フォールバック: デフォルト3キャラ
        for uid in [10000, 10001, 10002]:
            c.execute("INSERT INTO characters (account_id, unique_id, data) VALUES (?, ?, ?)",
                      (account_id, uid, "{}"))
            char_id = c.lastrowid
            char = make_character_db(account_id, uid, char_id, star_grade=5)
            c.execute("UPDATE characters SET data = ? WHERE server_id = ?",
                      (json.dumps(char), char_id))

    # Items — ダンプの全アイテムをそのまま追加
    try:
        dump_items = static_data.dump_items()
    except Exception:
        dump_items = []
    if dump_items:
        for di in dump_items:
            uid = di["UniqueId"]
            c.execute("INSERT INTO items (account_id, unique_id, data) VALUES (?, ?, ?)",
                      (account_id, uid, "{}"))
            item_id = c.lastrowid
            item_data = {
                "AccountServerId": account_id,
                "ServerId": item_id,
                "UniqueId": uid,
                "StackCount": di.get("StackCount", 0),
                "IsLocked": False,
            }
            c.execute("UPDATE items SET data = ? WHERE server_id = ?",
                      (json.dumps(item_data), item_id))
    else:
        # フォールバック: 最低限の有効アイテム (神名文字 UniqueId=23)
        for uid, count in [(23, 10)]:
            c.execute("INSERT INTO items (account_id, unique_id, data) VALUES (?, ?, ?)",
                      (account_id, uid, "{}"))
            item_id = c.lastrowid
            c.execute("UPDATE items SET data = ? WHERE server_id = ?",
                      (json.dumps(make_item_db(account_id, uid, item_id, count)), item_id))

    # Echelons
    for i in range(1, 4):
        echelon = make_echelon_db(account_id, echelon_type=i)
        c.execute("INSERT INTO echelons (account_id, echelon_type, data) VALUES (?, ?, ?)",
                  (account_id, i, json.dumps(echelon)))

    # Cafe x2 + デフォルト家具シード
    for cafe_id in range(1, 3):
        c.execute("INSERT INTO cafes (account_id, cafe_id, data) VALUES (?, ?, ?)",
                  (account_id, cafe_id, "{}"))
        cafe_server_id = c.lastrowid
        cafe = make_cafe_db(account_id, cafe_id, cafe_server_id)
        c.execute("UPDATE cafes SET data = ? WHERE cafe_server_id = ?",
                  (json.dumps(cafe), cafe_server_id))
        # デフォルト家具を挿入 (カフェが暗くならないよう基本家具をシード)
        for tmpl in _DEFAULT_FURNITURE_TEMPLATES.get(cafe_id, []):
            c.execute("INSERT INTO furniture (account_id, cafe_id, data) VALUES (?, ?, ?)",
                      (account_id, cafe_id, "{}"))
            furn_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]
            fdata = {**tmpl, "CafeDBId": cafe_server_id, "ItemDeploySequence": furn_id, "ServerId": furn_id}
            c.execute("UPDATE furniture SET data = ? WHERE server_id = ?",
                      (json.dumps(fdata), furn_id))

    # Welcome Mail
    c.execute("INSERT INTO mails (account_id, received, data) VALUES (?, 0, ?)",
              (account_id, "{}"))
    mail_id = c.lastrowid
    mail = make_mail_db(account_id, mail_id, sender="Shittim Server", comment="Welcome! Have 1000 Gems.")
    c.execute("UPDATE mails SET data = ? WHERE mail_id = ?",
              (json.dumps(mail), mail_id))

    # Raid Lobby
    raid_lobby = make_raid_lobby_db(account_id)
    c.execute("INSERT INTO raid_lobby (account_id, data) VALUES (?, ?)",
              (account_id, json.dumps(raid_lobby)))

    # Arena
    arena = make_arena_player_info(account_id)
    c.execute("INSERT INTO arena (account_id, data) VALUES (?, ?)",
              (account_id, json.dumps(arena)))

    # Tutorial — 全チュートリアル完了済みで初期化
    _COMPLETED_TUTORIAL_IDS = [1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,24,25,26,27]
    c.execute("INSERT INTO tutorials (account_id, ids) VALUES (?, ?)",
              (account_id, json.dumps(_COMPLETED_TUTORIAL_IDS)))

    # Stage History — dumps_old_5 の全クリア済みステージを DB に投入
    try:
        stage_list = static_data.dump_stage_history()
        for s in stage_list:
            sid = s.get("StageUniqueId")
            if sid:
                c.execute(
                    "INSERT OR IGNORE INTO stage_history (account_id, stage_id, data) VALUES (?, ?, ?)",
                    (account_id, sid, json.dumps(s))
                )
    except Exception:
        pass

    # Chapter Clear Rewards — dumps_old_5 のチャプタークリア報酬
    try:
        reward_list = static_data.dump_chapter_rewards()
        for r in reward_list:
            cid = r.get("ChapterUniqueId")
            if cid:
                c.execute(
                    "INSERT OR IGNORE INTO chapter_clear_rewards (account_id, chapter_id, data) VALUES (?, ?, ?)",
                    (account_id, cid, json.dumps(r))
                )
    except Exception:
        pass


def get_account_by_yostar(yostar_uid: str) -> Optional[dict]:
    conn = get_conn()
    row = conn.execute("SELECT data FROM accounts WHERE yostar_uid = ?", (str(yostar_uid),)).fetchone()
    return json.loads(row["data"]) if row else None


def get_account(account_id: int) -> Optional[dict]:
    conn = get_conn()
    row = conn.execute("SELECT data FROM accounts WHERE id = ?", (account_id,)).fetchone()
    return json.loads(row["data"]) if row else None


def get_yostar_uid_for_account(account_id: int) -> Optional[str]:
    conn = get_conn()
    row = conn.execute("SELECT yostar_uid FROM accounts WHERE id = ?", (account_id,)).fetchone()
    return row["yostar_uid"] if row else None


def update_account(account_id: int, data: dict):
    conn = get_conn()
    conn.execute("UPDATE accounts SET data = ? WHERE id = ?", (json.dumps(data), account_id))
    conn.commit()


# ─────────────────────────────────────────────
#  Currency
# ─────────────────────────────────────────────
def reset_currencies():
    """UpdateTimeDict が古い形式(+00:00付き)の場合、全アカウントの通貨データを再生成する"""
    conn = get_conn()
    rows = conn.execute("SELECT account_id, data FROM currencies").fetchall()
    updated = 0
    for row in rows:
        data = json.loads(row["data"])
        utd = data.get("UpdateTimeDict", {})
        if any("+00:00" in str(v) for v in utd.values()):
            fresh = make_currency_db(row["account_id"])
            conn.execute("UPDATE currencies SET data = ? WHERE account_id = ?",
                         (json.dumps(fresh), row["account_id"]))
            updated += 1
    if updated:
        conn.commit()
    return updated


def _apply_ap_regen(data: dict) -> dict:
    """
    UpdateTimeDict.ActionPoint を基準にAP自然回復を計算して返す。
    DBは書き換えない (呼び出し元が必要に応じて保存する)。
    回復レート: 1AP / 6分 = 1AP / 360秒
    上限: 2 * AccountLevel + 60
    """
    from datetime import datetime
    try:
        cd = data.get("CurrencyDict", {})
        ut = data.get("UpdateTimeDict", {})
        stored_ap = cd.get("ActionPoint", 0)
        account_level = data.get("AccountLevel", 71)
        max_ap = 2 * account_level + 60  # 例: level71 → 202

        if stored_ap >= max_ap:
            return data  # 上限以上ならそれ以上回復しない

        update_time_str = ut.get("ActionPoint")
        if not update_time_str:
            return data

        from datetime import timezone
        elapsed_sec = max(0.0, (datetime.now(timezone.utc).replace(tzinfo=None) - datetime.fromisoformat(update_time_str)).total_seconds())
        regen = int(elapsed_sec / 360)  # 1AP per 6min
        if regen <= 0:
            return data

        new_ap = min(stored_ap + regen, max_ap)
        # 変化がある場合のみコピーして更新 (DBには書き込まない)
        data = dict(data)
        data["CurrencyDict"] = dict(cd)
        data["CurrencyDict"]["ActionPoint"] = new_ap
        # UpdateTimeDict.ActionPoint を「回復した端数分だけ戻した時刻」に調整
        # → 次回呼び出しで二重計算しないよう consumed した秒だけ進める
        consumed_sec = regen * 360
        from datetime import timedelta
        new_ts = datetime.fromisoformat(update_time_str) + timedelta(seconds=consumed_sec)
        data["UpdateTimeDict"] = dict(ut)
        data["UpdateTimeDict"]["ActionPoint"] = new_ts.strftime("%Y-%m-%dT%H:%M:%S")
    except Exception:
        pass
    return data


def get_currency(account_id: int) -> dict:
    conn = get_conn()
    row = conn.execute("SELECT data FROM currencies WHERE account_id = ?", (account_id,)).fetchone()
    data = json.loads(row["data"]) if row else make_currency_db(account_id)
    # 旧形式の補完: AccountLevel / AcademyLocationRankSum がなければ追加
    data.setdefault("AccountLevel", 71)
    data["AcademyLocationRankSum"] = 88
    # AP自然回復を適用 (クライアントと同じ値を返す)
    data = _apply_ap_regen(data)
    # チケット未初期化の既存アカウント補完: 0 のまま DB に残っている場合に補充
    _ensure_dungeon_tickets(account_id, data, conn)
    return data


# チケット種別ごとのデフォルト枚数
_TICKET_DEFAULTS = {
    "ChaserTotalTicket": 6,
    "SchoolDungeonTotalTicket": 6,
    "WeekDungeonChaserATicket": 3,
    "WeekDungeonChaserBTicket": 3,
    "WeekDungeonChaserCTicket": 3,
    "SchoolDungeonATicket": 3,
    "SchoolDungeonBTicket": 3,
    "SchoolDungeonCTicket": 3,
    "RaidTicket": 3,
}


def _ensure_dungeon_tickets(account_id: int, data: dict, conn) -> None:
    """チケットが 0 かつ最終更新から 24 時間以上経過している場合に補充する。
    これにより「初期値 0 のまま放置」と「日次リセット」の両方を対処する。"""
    from datetime import datetime, timedelta
    cd  = data.setdefault("CurrencyDict", {})
    utd = data.setdefault("UpdateTimeDict", {})
    now = datetime.now()
    changed = False
    for key, default in _TICKET_DEFAULTS.items():
        if cd.get(key, -1) == 0:
            # UpdateTimeDict の更新日時を確認
            last_str = utd.get(key, "2000-01-01T00:00:00")
            try:
                last_dt = datetime.fromisoformat(last_str)
            except ValueError:
                last_dt = datetime(2000, 1, 1)
            if now - last_dt >= timedelta(hours=24):
                cd[key]  = default
                utd[key] = now.strftime("%Y-%m-%dT%H:%M:%S")
                changed  = True
        elif key not in cd:
            cd[key] = default
            changed  = True
    if changed:
        conn.execute(
            "INSERT OR REPLACE INTO currencies (account_id, data) VALUES (?, ?)",
            (account_id, json.dumps(data))
        )
        conn.commit()


def update_currency(account_id: int, data: dict):
    conn = get_conn()
    # CurrencyDict / UpdateTimeDict から数値キー (整数のEnum値) を除去する
    for key in ("CurrencyDict", "UpdateTimeDict"):
        if key in data and isinstance(data[key], dict):
            data[key] = {k: v for k, v in data[key].items() if not str(k).isdigit()}
    conn.execute("INSERT OR REPLACE INTO currencies (account_id, data) VALUES (?, ?)",
                 (account_id, json.dumps(data)))
    conn.commit()


# ─────────────────────────────────────────────
#  Characters
# ─────────────────────────────────────────────
def get_characters(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute("SELECT data FROM characters WHERE account_id = ?", (account_id,)).fetchall()
    return [json.loads(r["data"]) for r in rows]


def add_character(account_id: int, unique_id: int, star_grade: int = 1) -> dict:
    conn = get_conn()
    conn.execute("INSERT INTO characters (account_id, unique_id, data) VALUES (?, ?, ?)",
                 (account_id, unique_id, "{}"))
    char_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    char = make_character_db(account_id, unique_id, char_id, star_grade)
    conn.execute("UPDATE characters SET data = ? WHERE server_id = ?", (json.dumps(char), char_id))
    conn.commit()
    return char


def update_character(char_server_id: int, data: dict):
    conn = get_conn()
    conn.execute("UPDATE characters SET data = ? WHERE server_id = ?",
                 (json.dumps(data), char_server_id))
    conn.commit()


def get_character_by_unique_id(account_id: int, unique_id: int) -> dict | None:
    conn = get_conn()
    row = conn.execute(
        "SELECT data FROM characters WHERE account_id = ? AND unique_id = ? LIMIT 1",
        (account_id, unique_id),
    ).fetchone()
    return json.loads(row["data"]) if row else None


# ─────────────────────────────────────────────
#  Items
# ─────────────────────────────────────────────
def get_items(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute("SELECT data FROM items WHERE account_id = ?", (account_id,)).fetchall()
    items = [json.loads(r["data"]) for r in rows]
    for item in items:
        item.setdefault("Type", 4)
    return items


def add_or_update_item(account_id: int, unique_id: int, delta: int) -> dict:
    """unique_id のアイテムの数量を delta 増減する。存在しない場合は新規作成。"""
    conn = get_conn()
    row = conn.execute(
        "SELECT server_id, data FROM items WHERE account_id = ? AND unique_id = ?",
        (account_id, unique_id)
    ).fetchone()
    if row:
        item = json.loads(row["data"])
        item.setdefault("Type", 4)
        item["StackCount"] = max(0, item["StackCount"] + delta)
        conn.execute("UPDATE items SET data = ? WHERE server_id = ?",
                     (json.dumps(item), row["server_id"]))
    else:
        conn.execute("INSERT INTO items (account_id, unique_id, data) VALUES (?, ?, ?)",
                     (account_id, unique_id, "{}"))
        item_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        item = make_item_db(account_id, unique_id, item_id, max(0, delta))
        conn.execute("UPDATE items SET data = ? WHERE server_id = ?", (json.dumps(item), item_id))
    conn.commit()
    return item


# ─────────────────────────────────────────────
#  Equipment
# ─────────────────────────────────────────────
def get_equipment(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute("SELECT server_id, data FROM equipment WHERE account_id = ?", (account_id,)).fetchall()
    results = []
    for r in rows:
        d = json.loads(r["data"])
        d["ServerId"] = r["server_id"]
        results.append(d)
    return results


def add_equipment(account_id: int, unique_id: int, tier: int = 1, stack_count: int = 999) -> dict:
    conn = get_conn()
    data = {
        "AccountServerId": account_id,
        "UniqueId": unique_id,
        "Level": 1,
        "Exp": 0,
        "Tier": tier,
        "StackCount": stack_count,
        "BoundCharacterServerId": 0,
        "IsLocked": False,
    }
    cur = conn.execute(
        "INSERT INTO equipment (account_id, unique_id, data) VALUES (?, ?, ?)",
        (account_id, unique_id, json.dumps(data)),
    )
    conn.commit()
    data["ServerId"] = cur.lastrowid
    return data


def get_equipment_by_server_id(server_id: int) -> dict | None:
    conn = get_conn()
    row = conn.execute("SELECT server_id, data FROM equipment WHERE server_id = ?", (server_id,)).fetchone()
    if not row:
        return None
    d = json.loads(row["data"])
    d["ServerId"] = row["server_id"]
    return d


def update_equipment(server_id: int, data: dict):
    conn = get_conn()
    conn.execute("UPDATE equipment SET data = ? WHERE server_id = ?", (json.dumps(data), server_id))
    conn.commit()


def delete_equipment(server_id: int):
    conn = get_conn()
    conn.execute("DELETE FROM equipment WHERE server_id = ?", (server_id,))
    conn.commit()


# ─────────────────────────────────────────────
#  Echelons
# ─────────────────────────────────────────────
def get_echelons(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute("SELECT data FROM echelons WHERE account_id = ?", (account_id,)).fetchall()
    return [json.loads(r["data"]) for r in rows]


def save_echelon(account_id: int, echelon_type: int, data: dict):
    conn = get_conn()
    row = conn.execute(
        "SELECT id FROM echelons WHERE account_id = ? AND echelon_type = ?",
        (account_id, echelon_type)
    ).fetchone()
    if row:
        conn.execute("UPDATE echelons SET data = ? WHERE id = ?", (json.dumps(data), row["id"]))
    else:
        conn.execute("INSERT INTO echelons (account_id, echelon_type, data) VALUES (?, ?, ?)",
                     (account_id, echelon_type, json.dumps(data)))
    conn.commit()


# ─────────────────────────────────────────────
#  Cafe
# ─────────────────────────────────────────────

# デフォルト家具テンプレート (CafeDBId/ItemDeploySequence/ServerId は挿入時に設定)
# CafeId=1: UniqueId 1,2,4-11 (UniqueId=3 なし)
# CafeId=2: UniqueId 1,2,3,4-11
_DEFAULT_FURNITURE_TEMPLATES: dict = {
    1: [
        {"Type": 13, "Location": 2, "UniqueId": 1,  "StackCount": 1},
        {"Type": 13, "Location": 4, "UniqueId": 2,  "StackCount": 1},
        {"Type": 13, "Location": 4, "UniqueId": 4,  "StackCount": 1, "PositionX": 8.5, "PositionY": 3.0},
        {"Type": 13, "Location": 2, "UniqueId": 5,  "StackCount": 1, "PositionX": 3.0, "PositionY": 1.5, "Rotation": 270.0},
        {"Type": 13, "Location": 2, "UniqueId": 6,  "StackCount": 1, "PositionX": 7.5, "PositionY": 8.5},
        {"Type": 13, "Location": 2, "UniqueId": 7,  "StackCount": 1, "PositionX": 7.5, "PositionY": 6.5},
        {"Type": 13, "Location": 2, "UniqueId": 8,  "StackCount": 1, "PositionX": 9.5, "PositionY": 8.5},
        {"Type": 13, "Location": 2, "UniqueId": 9,  "StackCount": 1, "PositionX": 4.5, "PositionY": 0.5},
        {"Type": 13, "Location": 2, "UniqueId": 10, "StackCount": 1, "PositionX": 7.5, "PositionY": 8.5},
        {"Type": 13, "Location": 3, "UniqueId": 11, "StackCount": 1, "PositionX": 7.5, "PositionY": 3.0},
    ],
    2: [
        {"Type": 13, "Location": 2, "UniqueId": 1,  "StackCount": 1},
        {"Type": 13, "Location": 4, "UniqueId": 2,  "StackCount": 1},
        {"Type": 13, "Location": 3, "UniqueId": 3,  "StackCount": 1},
        {"Type": 13, "Location": 4, "UniqueId": 4,  "StackCount": 1, "PositionX": 8.5, "PositionY": 3.0},
        {"Type": 13, "Location": 2, "UniqueId": 5,  "StackCount": 1, "PositionX": 3.0, "PositionY": 1.5, "Rotation": 270.0},
        {"Type": 13, "Location": 2, "UniqueId": 6,  "StackCount": 1, "PositionX": 7.5, "PositionY": 8.5},
        {"Type": 13, "Location": 2, "UniqueId": 7,  "StackCount": 1, "PositionX": 7.5, "PositionY": 6.5},
        {"Type": 13, "Location": 2, "UniqueId": 8,  "StackCount": 1, "PositionX": 9.5, "PositionY": 8.5},
        {"Type": 13, "Location": 2, "UniqueId": 9,  "StackCount": 1, "PositionX": 4.5, "PositionY": 0.5},
        {"Type": 13, "Location": 2, "UniqueId": 10, "StackCount": 1, "PositionX": 7.5, "PositionY": 8.5},
        {"Type": 13, "Location": 3, "UniqueId": 11, "StackCount": 1, "PositionX": 7.5, "PositionY": 3.0},
    ],
}


def get_cafes(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute("SELECT data FROM cafes WHERE account_id = ?", (account_id,)).fetchall()
    return [json.loads(r["data"]) for r in rows]


def update_cafe(cafe_server_id: int, data: dict):
    conn = get_conn()
    conn.execute("UPDATE cafes SET data = ? WHERE cafe_server_id = ?",
                 (json.dumps(data), cafe_server_id))
    conn.commit()


def get_furniture(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute("SELECT data FROM furniture WHERE account_id = ?", (account_id,)).fetchall()
    return [json.loads(r["data"]) for r in rows]


def get_furniture_by_cafe_id(account_id: int, cafe_id: int) -> list:
    conn = get_conn()
    rows = conn.execute(
        "SELECT data FROM furniture WHERE account_id = ? AND cafe_id = ?",
        (account_id, cafe_id)
    ).fetchall()
    return [json.loads(r["data"]) for r in rows]


def seed_default_furniture(account_id: int, cafe_id: int, cafe_db_id: int) -> list:
    """デフォルト家具を DB に挿入し、挿入した家具リストを返す。
    既存アカウントの lazy migration にも使用する。
    """
    templates = _DEFAULT_FURNITURE_TEMPLATES.get(cafe_id, [])
    conn = get_conn()
    result = []
    for tmpl in templates:
        conn.execute(
            "INSERT INTO furniture (account_id, cafe_id, data) VALUES (?, ?, ?)",
            (account_id, cafe_id, "{}")
        )
        server_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        data = {**tmpl, "CafeDBId": cafe_db_id, "ItemDeploySequence": server_id, "ServerId": server_id}
        conn.execute("UPDATE furniture SET data = ? WHERE server_id = ?",
                     (json.dumps(data), server_id))
        result.append(data)
    conn.commit()
    return result


# ─────────────────────────────────────────────
#  Mail
# ─────────────────────────────────────────────
def get_mails(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute(
        "SELECT mail_id, received, data FROM mails WHERE account_id = ?", (account_id,)
    ).fetchall()
    result = []
    for r in rows:
        m = json.loads(r["data"])
        m["IsReceived"] = bool(r["received"])
        result.append(m)
    return result


def receive_mail(account_id: int, mail_id: int) -> Optional[dict]:
    conn = get_conn()
    row = conn.execute(
        "SELECT mail_id, received, data FROM mails WHERE account_id = ? AND mail_id = ?",
        (account_id, mail_id)
    ).fetchone()
    if not row or row["received"]:
        return None
    mail = json.loads(row["data"])
    conn.execute("UPDATE mails SET received = 1 WHERE mail_id = ?", (mail_id,))
    conn.commit()
    mail["IsReceived"] = True
    return mail


# ─────────────────────────────────────────────
#  Raid Lobby
# ─────────────────────────────────────────────
def get_raid_lobby(account_id: int) -> dict:
    conn = get_conn()
    row = conn.execute("SELECT data FROM raid_lobby WHERE account_id = ?", (account_id,)).fetchone()
    return json.loads(row["data"]) if row else make_raid_lobby_db(account_id)


def update_raid_lobby(account_id: int, data: dict):
    conn = get_conn()
    conn.execute("INSERT OR REPLACE INTO raid_lobby (account_id, data) VALUES (?, ?)",
                 (account_id, json.dumps(data)))
    conn.commit()


# ─────────────────────────────────────────────
#  Arena
# ─────────────────────────────────────────────
def get_arena(account_id: int) -> dict:
    conn = get_conn()
    row = conn.execute("SELECT data FROM arena WHERE account_id = ?", (account_id,)).fetchone()
    return json.loads(row["data"]) if row else make_arena_player_info(account_id)


# ─────────────────────────────────────────────
#  Attendance
# ─────────────────────────────────────────────
def get_attendance_history(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute(
        "SELECT step, data FROM attendance_history WHERE account_id = ?", (account_id,)
    ).fetchall()
    # 同じ book の複数行を AttendedDay にマージして返す (公式: 1 book = 1 object)
    merged: dict = {}
    for row in rows:
        d = json.loads(row["data"])
        book_id = d.get("AttendanceBookUniqueId")
        if book_id not in merged:
            merged[book_id] = {"AttendanceBookUniqueId": book_id, "AttendedDay": {}}
        attended = d.get("AttendedDay", {})
        if attended:
            merged[book_id]["AttendedDay"].update(attended)
        else:
            # 旧フォーマット互換: Step + RewardDate → AttendedDay に変換
            step_val = d.get("Step", row["step"])
            reward_date = d.get("RewardDate")
            if reward_date and step_val is not None:
                merged[book_id]["AttendedDay"][str(step_val)] = reward_date
    return list(merged.values())


def upsert_attendance_book(account_id: int, book_unique_id: int, attended_day: dict):
    """出席履歴を book 単位で丸ごと保存 (step=0 の1行に全日分を格納)"""
    conn = get_conn()
    data = {
        "AttendanceBookUniqueId": book_unique_id,
        "AttendedDay": attended_day,
    }
    # 古い複数行データを削除してから1行で保存
    conn.execute(
        "DELETE FROM attendance_history WHERE account_id = ? AND book_unique_id = ?",
        (account_id, book_unique_id)
    )
    conn.execute(
        "INSERT INTO attendance_history (account_id, book_unique_id, step, data) VALUES (?,?,0,?)",
        (account_id, book_unique_id, json.dumps(data))
    )
    conn.commit()


def upsert_attendance_history(account_id: int, book_unique_id: int, step: int, data: dict):
    conn = get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO attendance_history (account_id, book_unique_id, step, data) VALUES (?,?,?,?)",
        (account_id, book_unique_id, step, json.dumps(data))
    )
    conn.commit()


def delete_attendance_history(account_id: int, book_unique_id: int):
    """出席履歴を book 単位で全削除 (サイクルリセット用)"""
    conn = get_conn()
    conn.execute(
        "DELETE FROM attendance_history WHERE account_id = ? AND book_unique_id = ?",
        (account_id, book_unique_id)
    )
    conn.commit()


# ─────────────────────────────────────────────
#  Tutorial
# ─────────────────────────────────────────────
def ensure_full_account(account_id: int) -> bool:
    """
    既存アカウントのキャラ・アイテムが少ない場合、ダンプから全データを追加する。
    戻り値: True = 追加あり、False = 既に十分
    """
    import static_data
    conn = get_conn()
    c = conn.cursor()

    # キャラ数チェック: 200未満ならダンプから補充 (全255体対応)
    char_count = conn.execute(
        "SELECT COUNT(*) FROM characters WHERE account_id = ?", (account_id,)
    ).fetchone()[0]
    needs_chars = char_count < 200

    # アイテム数チェック: 50未満なら補充
    item_count = conn.execute(
        "SELECT COUNT(*) FROM items WHERE account_id = ?", (account_id,)
    ).fetchone()[0]
    needs_items = item_count < 50

    # チュートリアル: 空リストなら完了済みで更新
    tut_row = conn.execute("SELECT ids FROM tutorials WHERE account_id = ?", (account_id,)).fetchone()
    if tut_row is None:
        _COMPLETED = [1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,24,25,26,27]
        conn.execute("INSERT OR REPLACE INTO tutorials (account_id, ids) VALUES (?, ?)",
                     (account_id, json.dumps(_COMPLETED)))
        conn.commit()
    elif json.loads(tut_row["ids"]) == []:
        _COMPLETED = [1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,24,25,26,27]
        conn.execute("UPDATE tutorials SET ids = ? WHERE account_id = ?",
                     (json.dumps(_COMPLETED), account_id))
        conn.commit()

    # ステージ履歴: 0件なら dumps_old_5 から補充
    stage_count = conn.execute(
        "SELECT COUNT(*) FROM stage_history WHERE account_id = ?", (account_id,)
    ).fetchone()[0]
    if stage_count == 0:
        try:
            stage_list = static_data.dump_stage_history()
            for s in stage_list:
                sid = s.get("StageUniqueId")
                if sid:
                    conn.execute(
                        "INSERT OR IGNORE INTO stage_history (account_id, stage_id, data) VALUES (?, ?, ?)",
                        (account_id, sid, json.dumps(s))
                    )
            cr_list = static_data.dump_chapter_rewards()
            for r in cr_list:
                cid = r.get("ChapterUniqueId")
                if cid:
                    conn.execute(
                        "INSERT OR IGNORE INTO chapter_clear_rewards (account_id, chapter_id, data) VALUES (?, ?, ?)",
                        (account_id, cid, json.dumps(r))
                    )
            conn.commit()
            print(f"[DB] ensure_full_account: ステージ履歴補充完了 account={account_id}")
        except Exception as e:
            print(f"[DB] ensure_full_account: ステージ履歴補充エラー: {e}")

    if not needs_chars and not needs_items:
        return False

    if needs_chars:
        try:
            dump_chars = static_data.dump_characters()
        except Exception:
            dump_chars = []
        existing_uids = {
            row[0] for row in conn.execute(
                "SELECT unique_id FROM characters WHERE account_id = ?", (account_id,)
            )
        }
        for dc in dump_chars:
            uid = dc["UniqueId"]
            if uid in existing_uids:
                continue
            c.execute("INSERT INTO characters (account_id, unique_id, data) VALUES (?, ?, ?)",
                      (account_id, uid, "{}"))
            char_id = c.lastrowid
            char_data = {
                "AccountServerId": account_id,
                "ServerId": char_id,
                "UniqueId": uid,
                "Type": dc.get("Type", 1),
                "StarGrade": 5,
                "Level": 90,
                "Exp": 0,
                "FavorRank": 20,
                "FavorExp": 0,
                "PublicSkillLevel": 10,
                "ExSkillLevel": 5,
                "PassiveSkillLevel": 10,
                "ExtraPassiveSkillLevel": 10,
                "LeaderSkillLevel": 1,
                "IsNew": False,
                "IsLocked": False,
                "IsFavorite": False,
                "EquipmentServerIds": [0, 0, 0],
                "PotentialStats": {"1": 0, "2": 0, "3": 0},
                "CostumeUniqueId": 0,
            }
            c.execute("UPDATE characters SET data = ? WHERE server_id = ?",
                      (json.dumps(char_data), char_id))
        print(f"[DB] ensure_full_account: キャラ補充完了 account={account_id}")

    if needs_items:
        try:
            dump_items = static_data.dump_items()
        except Exception:
            dump_items = []
        existing_uids = {
            row[0] for row in conn.execute(
                "SELECT unique_id FROM items WHERE account_id = ?", (account_id,)
            )
        }
        for di in dump_items:
            uid = di["UniqueId"]
            if uid in existing_uids:
                continue
            c.execute("INSERT INTO items (account_id, unique_id, data) VALUES (?, ?, ?)",
                      (account_id, uid, "{}"))
            item_id = c.lastrowid
            item_data = {
                "AccountServerId": account_id,
                "ServerId": item_id,
                "UniqueId": uid,
                "StackCount": di.get("StackCount", 0),
                "IsLocked": False,
            }
            c.execute("UPDATE items SET data = ? WHERE server_id = ?",
                      (json.dumps(item_data), item_id))
        print(f"[DB] ensure_full_account: アイテム補充完了 account={account_id}")

    conn.commit()
    return True


def get_first_account_id() -> Optional[int]:
    """DB内の最初のアカウントIDを返す (セッション切れ時のフォールバック用)"""
    conn = get_conn()
    row = conn.execute("SELECT id FROM accounts ORDER BY id LIMIT 1").fetchone()
    return row["id"] if row else None


def get_tutorials(account_id: int) -> list:
    conn = get_conn()
    row = conn.execute("SELECT ids FROM tutorials WHERE account_id = ?", (account_id,)).fetchone()
    return json.loads(row["ids"]) if row else []


def set_tutorials(account_id: int, ids: list):
    conn = get_conn()
    conn.execute("INSERT OR REPLACE INTO tutorials (account_id, ids) VALUES (?, ?)",
                 (account_id, json.dumps(ids)))
    conn.commit()


# ─────────────────────────────────────────────
#  Stage History
# ─────────────────────────────────────────────
def get_stage_history(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute(
        "SELECT data FROM stage_history WHERE account_id = ? ORDER BY stage_id",
        (account_id,)
    ).fetchall()
    return [json.loads(r["data"]) for r in rows]


def upsert_stage_history(account_id: int, stage_id: int, data: dict):
    conn = get_conn()
    existing = conn.execute(
        "SELECT data FROM stage_history WHERE account_id = ? AND stage_id = ?",
        (account_id, stage_id)
    ).fetchone()
    if existing:
        prev = json.loads(existing["data"])
        # TacticClearCount を加算
        prev_count = prev.get("TacticClearCountWithRankSRecord", 0)
        data["TacticClearCountWithRankSRecord"] = prev_count + 1
        # ClearTurnRecord は最小値を保持
        data["ClearTurnRecord"] = min(
            prev.get("ClearTurnRecord", data.get("ClearTurnRecord", 99)),
            data.get("ClearTurnRecord", 99)
        )
        # 初回クリア日付を保持
        for key in ("FirstClearRewardReceive", "StarRewardReceive"):
            if prev.get(key):
                data[key] = prev[key]
    conn.execute(
        "INSERT OR REPLACE INTO stage_history (account_id, stage_id, data) VALUES (?, ?, ?)",
        (account_id, stage_id, json.dumps(data))
    )
    conn.commit()


def seed_stage_history(account_id: int, stage_list: list):
    """アカウント作成時にステージ履歴を一括挿入。既存データは上書きしない。"""
    conn = get_conn()
    for s in stage_list:
        stage_id = s.get("StageUniqueId")
        if not stage_id:
            continue
        existing = conn.execute(
            "SELECT 1 FROM stage_history WHERE account_id = ? AND stage_id = ?",
            (account_id, stage_id)
        ).fetchone()
        if not existing:
            conn.execute(
                "INSERT INTO stage_history (account_id, stage_id, data) VALUES (?, ?, ?)",
                (account_id, stage_id, json.dumps(s))
            )
    conn.commit()


# ─────────────────────────────────────────────
#  Chapter Clear Rewards
# ─────────────────────────────────────────────
def get_chapter_clear_rewards(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute(
        "SELECT data FROM chapter_clear_rewards WHERE account_id = ? ORDER BY chapter_id",
        (account_id,)
    ).fetchall()
    return [json.loads(r["data"]) for r in rows]


def seed_chapter_clear_rewards(account_id: int, reward_list: list):
    conn = get_conn()
    for r in reward_list:
        chapter_id = r.get("ChapterUniqueId")
        if not chapter_id:
            continue
        existing = conn.execute(
            "SELECT 1 FROM chapter_clear_rewards WHERE account_id = ? AND chapter_id = ?",
            (account_id, chapter_id)
        ).fetchone()
        if not existing:
            conn.execute(
                "INSERT INTO chapter_clear_rewards (account_id, chapter_id, data) VALUES (?, ?, ?)",
                (account_id, chapter_id, json.dumps(r))
            )
    conn.commit()


# ─────────────────────────────────────────────
#  Scenario History
# ─────────────────────────────────────────────
def get_scenario_history(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute(
        "SELECT data FROM scenario_history WHERE account_id = ? ORDER BY scenario_id",
        (account_id,)
    ).fetchall()
    return [json.loads(r["data"]) for r in rows]


def upsert_scenario_history(account_id: int, scenario_id: int, data: dict):
    conn = get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO scenario_history (account_id, scenario_id, data) VALUES (?, ?, ?)",
        (account_id, scenario_id, json.dumps(data))
    )
    conn.commit()


def get_scenario_group_history(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute(
        "SELECT data FROM scenario_group_history WHERE account_id = ? ORDER BY group_id",
        (account_id,)
    ).fetchall()
    return [json.loads(r["data"]) for r in rows]


def upsert_scenario_group_history(account_id: int, group_id: int, data: dict):
    conn = get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO scenario_group_history (account_id, group_id, data) VALUES (?, ?, ?)",
        (account_id, group_id, json.dumps(data))
    )
    conn.commit()


# ─────────────────────────────────────────────
#  MomoTalk
# ─────────────────────────────────────────────
def get_momotalk_outlines(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute(
        "SELECT data FROM momotalk_outlines WHERE account_id = ?", (account_id,)
    ).fetchall()
    return [json.loads(r["data"]) for r in rows]


def upsert_momotalk_outline(account_id: int, char_db_id: int, data: dict):
    conn = get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO momotalk_outlines (account_id, char_db_id, data) VALUES (?, ?, ?)",
        (account_id, char_db_id, json.dumps(data))
    )
    conn.commit()


def get_momotalk_choices(account_id: int, char_db_id: int) -> list:
    conn = get_conn()
    rows = conn.execute(
        "SELECT data FROM momotalk_choices WHERE account_id = ? AND char_db_id = ?",
        (account_id, char_db_id)
    ).fetchall()
    return [json.loads(r["data"]) for r in rows]


def upsert_momotalk_choice(account_id: int, char_db_id: int, group_id: int, data: dict):
    conn = get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO momotalk_choices (account_id, char_db_id, group_id, data) VALUES (?, ?, ?, ?)",
        (account_id, char_db_id, group_id, json.dumps(data))
    )
    conn.commit()


# ─────────────────────────────────────────────
#  Craft Progress
# ─────────────────────────────────────────────
def get_craft_progress(account_id: int) -> Optional[dict]:
    """進行中のクラフトを返す。なければ None。"""
    conn = get_conn()
    row = conn.execute(
        "SELECT data FROM craft_progress WHERE account_id = ?", (account_id,)
    ).fetchone()
    return json.loads(row["data"]) if row else None


def save_craft_progress(account_id: int, data: dict):
    """クラフト進捗を保存/更新する。"""
    conn = get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO craft_progress (account_id, data) VALUES (?, ?)",
        (account_id, json.dumps(data))
    )
    conn.commit()


def delete_craft_progress(account_id: int):
    """クラフト進捗を削除する (報酬受け取り後)。"""
    conn = get_conn()
    conn.execute("DELETE FROM craft_progress WHERE account_id = ?", (account_id,))
    conn.commit()


# ─────────────────────────────────────────────
#  武器 (Weapons)
# ─────────────────────────────────────────────
def get_weapons(account_id: int) -> list:
    conn = get_conn()
    rows = conn.execute(
        "SELECT server_id, data FROM weapons WHERE account_id = ?", (account_id,)
    ).fetchall()
    results = []
    for r in rows:
        d = json.loads(r["data"])
        d["ServerId"] = r["server_id"]
        results.append(d)
    return results


def get_weapon_by_character(account_id: int, char_server_id: int) -> dict | None:
    conn = get_conn()
    row = conn.execute(
        "SELECT server_id, data FROM weapons WHERE account_id = ? AND bound_character_server_id = ?",
        (account_id, char_server_id),
    ).fetchone()
    if not row:
        return None
    d = json.loads(row["data"])
    d["ServerId"] = row["server_id"]
    return d


def add_weapon(account_id: int, unique_id: int, char_server_id: int, star_grade: int = 1) -> dict:
    conn = get_conn()
    data = {
        "AccountServerId": account_id,
        "UniqueId": unique_id,
        "BoundCharacterServerId": char_server_id,
        "StarGrade": star_grade,
        "Level": 1,
        "Exp": 0,
        "IsLocked": False,
    }
    cur = conn.execute(
        "INSERT OR REPLACE INTO weapons (account_id, unique_id, bound_character_server_id, data) VALUES (?, ?, ?, ?)",
        (account_id, unique_id, char_server_id, json.dumps(data)),
    )
    conn.commit()
    data["ServerId"] = cur.lastrowid
    return data


def update_weapon(server_id: int, data: dict):
    conn = get_conn()
    conn.execute(
        "UPDATE weapons SET data = ? WHERE server_id = ?",
        (json.dumps(data), server_id),
    )
    conn.commit()


# ─────────────────────────────────────────────
#  大決戦ロビー (EliminateRaid)
# ─────────────────────────────────────────────
def get_eliminate_raid_lobby(account_id: int) -> dict | None:
    conn = get_conn()
    row = conn.execute(
        "SELECT data FROM eliminate_raid_lobby WHERE account_id = ?", (account_id,)
    ).fetchone()
    if not row:
        return None
    return json.loads(row["data"])


def upsert_eliminate_raid_lobby(account_id: int, data: dict):
    conn = get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO eliminate_raid_lobby (account_id, data) VALUES (?, ?)",
        (account_id, json.dumps(data)),
    )
    conn.commit()


# ─────────────────────────────────────────────
#  総力戦ロビー (Raid) - v2
# ─────────────────────────────────────────────
def get_raid_lobby_v2(account_id: int) -> dict | None:
    """raid_lobby テーブルから総力戦ロビーデータを取得 (なければ None)"""
    conn = get_conn()
    row = conn.execute(
        "SELECT data FROM raid_lobby WHERE account_id = ?", (account_id,)
    ).fetchone()
    if not row:
        return None
    return json.loads(row["data"])


def upsert_raid_lobby(account_id: int, data: dict):
    """raid_lobby テーブルに総力戦ロビーデータを保存"""
    conn = get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO raid_lobby (account_id, data) VALUES (?, ?)",
        (account_id, json.dumps(data)),
    )
    conn.commit()


# ─────────────────────────────────────────────
#  メモリアルロビー
# ─────────────────────────────────────────────
def get_memory_lobbies(account_id: int) -> list[dict]:
    conn = get_conn()
    rows = conn.execute(
        "SELECT unique_id FROM memory_lobbies WHERE account_id = ?", (account_id,)
    ).fetchall()
    return [{"MemoryLobbyUniqueId": r["unique_id"]} for r in rows]


def add_memory_lobbies(account_id: int, unique_ids: list[int]) -> int:
    conn = get_conn()
    added = 0
    for uid in unique_ids:
        try:
            conn.execute(
                "INSERT OR IGNORE INTO memory_lobbies (account_id, unique_id) VALUES (?, ?)",
                (account_id, uid),
            )
            added += 1
        except Exception:
            pass
    conn.commit()
    return added
