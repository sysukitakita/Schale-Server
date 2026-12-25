"""
admin.py - Web管理パネル用 API エンドポイント

Flask Blueprint として実装。main.py から登録して使用する。
"""

import json
import os
from flask import Blueprint, jsonify, request, render_template

import db as database
from models import now_iso

admin_bp = Blueprint("admin", __name__, template_folder="templates")

_DIR = os.path.dirname(os.path.abspath(__file__))
_DATA_DIR = os.path.join(_DIR, "data")


# ─────────────────────────────────────────────
#  管理パネル画面
# ─────────────────────────────────────────────
@admin_bp.route("/admin")
def admin_page():
    return render_template("admin.html")


# ─────────────────────────────────────────────
#  アカウント一覧
# ─────────────────────────────────────────────
@admin_bp.route("/admin/api/accounts")
def api_accounts():
    conn = database.get_conn()
    rows = conn.execute("SELECT id, data FROM accounts ORDER BY id").fetchall()
    accounts = []
    for row in rows:
        acc = json.loads(row["data"])
        uid = row["id"]
        cur_row = conn.execute("SELECT data FROM currencies WHERE account_id = ?", (uid,)).fetchone()
        gem = 0
        gold = 0
        ap = 0
        if cur_row:
            cur = json.loads(cur_row["data"])
            cd = cur.get("CurrencyDict", {})
            gem = cd.get("Gem", 0) + cd.get("GemBonus", 0)
            gold = cd.get("Gold", 0)
            ap = cd.get("ActionPoint", 0)
        accounts.append({
            "uid": uid,
            "nickname": acc.get("Nickname", "???"),
            "level": acc.get("Level", 0),
            "gem": gem,
            "gold": gold,
            "ap": ap,
        })
    return jsonify(accounts)


# ─────────────────────────────────────────────
#  基本情報 取得・更新
# ─────────────────────────────────────────────
_RECRUIT_COIN_UID = 70184  # 呼び出しポイントのアイテムUniqueId


@admin_bp.route("/admin/api/account/<int:uid>")
def api_account_detail(uid):
    acc = database.get_account(uid)
    if acc is None:
        return jsonify({"error": "not found"}), 404
    currency = database.get_currency(uid)
    cd = currency.get("CurrencyDict", {})

    # 呼び出しポイント (アイテム UniqueId=70184)
    conn = database.get_conn()
    row = conn.execute(
        "SELECT data FROM items WHERE account_id = ? AND unique_id = ?",
        (uid, _RECRUIT_COIN_UID)
    ).fetchone()
    recruit_coin = json.loads(row["data"]).get("StackCount", 0) if row else 0

    return jsonify({
        "nickname": acc.get("Nickname", "???"),
        "level": acc.get("Level", 0),
        "gem": cd.get("Gem", 0) + cd.get("GemBonus", 0),
        "gold": cd.get("Gold", 0),
        "ap": cd.get("ActionPoint", 0),
        "recruit_coin": recruit_coin,
    })


@admin_bp.route("/admin/api/account/<int:uid>", methods=["POST"])
def api_account_update(uid):
    acc = database.get_account(uid)
    if acc is None:
        return jsonify({"error": "not found"}), 404

    data = request.json
    changed = False

    if "nickname" in data:
        acc["Nickname"] = data["nickname"]
        acc["CallName"] = data["nickname"]
        changed = True
    if "level" in data:
        level = max(1, int(data["level"]))
        acc["Level"] = level
        acc["Exp"] = 0
        changed = True
        # 通貨DBのAccountLevelも同期
        currency = database.get_currency(uid)
        currency["AccountLevel"] = level
        database.update_currency(uid, currency)

    if changed:
        database.update_account(uid, acc)

    # 通貨系
    currency = database.get_currency(uid)
    cd = currency.setdefault("CurrencyDict", {})
    ut = currency.setdefault("UpdateTimeDict", {})
    ts = now_iso()
    currency_changed = False

    if "gem" in data:
        amount = max(0, int(data["gem"]))
        cd["GemBonus"] = amount
        cd["Gem"] = 0
        ut["GemBonus"] = ts
        ut["Gem"] = ts
        currency_changed = True
    if "gold" in data:
        cd["Gold"] = max(0, int(data["gold"]))
        ut["Gold"] = ts
        currency_changed = True
    if "ap" in data:
        cd["ActionPoint"] = max(0, int(data["ap"]))
        ut["ActionPoint"] = ts
        currency_changed = True

    if currency_changed:
        database.update_currency(uid, currency)

    # 呼び出しポイント
    if "recruit_coin" in data:
        amount = max(0, int(data["recruit_coin"]))
        database.add_or_update_item(uid, _RECRUIT_COIN_UID, 0)  # 存在保証
        conn = database.get_conn()
        row = conn.execute(
            "SELECT server_id, data FROM items WHERE account_id = ? AND unique_id = ?",
            (uid, _RECRUIT_COIN_UID)
        ).fetchone()
        if row:
            d = json.loads(row["data"])
            d["StackCount"] = amount
            conn.execute("UPDATE items SET data = ? WHERE server_id = ?",
                         (json.dumps(d), row["server_id"]))
            conn.commit()

    return jsonify({"ok": True})


# ─────────────────────────────────────────────
#  生徒一覧・更新
# ─────────────────────────────────────────────
@admin_bp.route("/admin/api/characters/<int:uid>")
def api_characters(uid):
    conn = database.get_conn()
    rows = conn.execute(
        "SELECT server_id, unique_id, data FROM characters WHERE account_id = ?", (uid,)
    ).fetchall()
    owned = {}
    for r in rows:
        d = json.loads(r["data"])
        owned[r["unique_id"]] = {
            "server_id": r["server_id"],
            "unique_id": r["unique_id"],
            "star": d.get("StarGrade", 1),
            "level": d.get("Level", 1),
            "favor": d.get("FavorRank", 1),
            "owned": True,
        }

    # 全キャラIDを取得
    import static_data
    try:
        all_ids = static_data.dump_character_unique_ids()
    except Exception:
        all_ids = list(owned.keys())

    result = []
    for cid in sorted(all_ids):
        if cid in owned:
            result.append(owned[cid])
        else:
            result.append({
                "server_id": None,
                "unique_id": cid,
                "star": 0,
                "level": 0,
                "favor": 0,
                "owned": False,
            })

    # メモリアルロビー保有状況
    mem_lobbies = {m["MemoryLobbyUniqueId"] for m in database.get_memory_lobbies(uid)}

    return jsonify({"characters": result, "memory_lobbies": sorted(mem_lobbies)})


@admin_bp.route("/admin/api/character/<int:uid>/<int:unique_id>", methods=["POST"])
def api_character_update(uid, unique_id):
    data = request.json
    conn = database.get_conn()

    row = conn.execute(
        "SELECT server_id, data FROM characters WHERE account_id = ? AND unique_id = ?",
        (uid, unique_id)
    ).fetchone()

    if data.get("owned") is False:
        # 削除
        if row:
            conn.execute("DELETE FROM characters WHERE account_id = ? AND unique_id = ?", (uid, unique_id))
            conn.commit()
        return jsonify({"ok": True})

    if row is None:
        # 新規追加
        char = database.add_character(uid, unique_id, star_grade=data.get("star", 1))
        server_id = char["ServerId"]
    else:
        server_id = row["server_id"]
        char = json.loads(row["data"])

    if "star" in data:
        char["StarGrade"] = max(1, min(5, int(data["star"])))
    if "level" in data:
        char["Level"] = max(1, int(data["level"]))
    if "favor" in data:
        char["FavorRank"] = max(1, int(data["favor"]))

    database.update_character(server_id, char)
    return jsonify({"ok": True})


@admin_bp.route("/admin/api/characters/<int:uid>/bulk", methods=["POST"])
def api_characters_bulk(uid):
    """一括アクション: add_all, remove_all, max_all"""
    data = request.json
    action = data.get("action")

    if action == "add_all":
        import static_data
        try:
            all_ids = static_data.dump_character_unique_ids()
        except Exception:
            return jsonify({"error": "static_data unavailable"}), 500

        conn = database.get_conn()
        existing = {
            r[0] for r in conn.execute(
                "SELECT unique_id FROM characters WHERE account_id = ?", (uid,)
            ).fetchall()
        }
        for cid in all_ids:
            if cid not in existing:
                database.add_character(uid, cid, star_grade=5)

    elif action == "remove_all":
        conn = database.get_conn()
        conn.execute("DELETE FROM characters WHERE account_id = ?", (uid,))
        conn.commit()

    elif action == "max_all":
        conn = database.get_conn()
        rows = conn.execute(
            "SELECT server_id, data FROM characters WHERE account_id = ?", (uid,)
        ).fetchall()
        for r in rows:
            d = json.loads(r["data"])
            d["StarGrade"] = 5
            d["Level"] = 90
            d["FavorRank"] = 100
            d["FavorExp"] = 0
            d["PublicSkillLevel"] = 10
            d["ExSkillLevel"] = 5
            d["PassiveSkillLevel"] = 10
            d["ExtraPassiveSkillLevel"] = 10
            conn.execute("UPDATE characters SET data = ? WHERE server_id = ?",
                         (json.dumps(d), r["server_id"]))
        conn.commit()

    return jsonify({"ok": True})


# メモリアルロビー更新
@admin_bp.route("/admin/api/memory_lobby/<int:uid>", methods=["POST"])
def api_memory_lobby_update(uid):
    data = request.json
    unique_id = data.get("unique_id")
    owned = data.get("owned", False)

    if owned:
        database.add_memory_lobbies(uid, [unique_id])
    else:
        conn = database.get_conn()
        conn.execute("DELETE FROM memory_lobbies WHERE account_id = ? AND unique_id = ?",
                     (uid, unique_id))
        conn.commit()
    return jsonify({"ok": True})


@admin_bp.route("/admin/api/memory_lobby/<int:uid>/bulk", methods=["POST"])
def api_memory_lobby_bulk(uid):
    data = request.json
    action = data.get("action")
    if action == "add_all":
        mem_ids_json = os.path.join(_DATA_DIR, "memory_lobby_ids.json")
        if os.path.isfile(mem_ids_json):
            with open(mem_ids_json, encoding="utf-8") as f:
                all_ids = json.load(f)
        else:
            all_ids = []
        database.add_memory_lobbies(uid, all_ids)
    elif action == "remove_all":
        conn = database.get_conn()
        conn.execute("DELETE FROM memory_lobbies WHERE account_id = ?", (uid,))
        conn.commit()
    return jsonify({"ok": True})


# ─────────────────────────────────────────────
#  アイテム一覧・更新
# ─────────────────────────────────────────────
@admin_bp.route("/admin/api/items/<int:uid>")
def api_items(uid):
    conn = database.get_conn()
    rows = conn.execute(
        "SELECT server_id, unique_id, data FROM items WHERE account_id = ?", (uid,)
    ).fetchall()
    owned = {}
    for r in rows:
        d = json.loads(r["data"])
        owned[r["unique_id"]] = {
            "server_id": r["server_id"],
            "unique_id": r["unique_id"],
            "count": d.get("StackCount", 0),
            "owned": True,
        }

    # 全アイテムIDを取得
    item_ids_json = os.path.join(_DATA_DIR, "item_ids.json")
    if os.path.isfile(item_ids_json):
        with open(item_ids_json, encoding="utf-8") as f:
            all_ids = json.load(f)
    else:
        all_ids = list(owned.keys())

    result = []
    for iid in sorted(all_ids):
        if iid in owned:
            result.append(owned[iid])
        else:
            result.append({
                "server_id": None,
                "unique_id": iid,
                "count": 0,
                "owned": False,
            })

    return jsonify(result)


@admin_bp.route("/admin/api/item/<int:uid>/<int:unique_id>", methods=["POST"])
def api_item_update(uid, unique_id):
    data = request.json
    conn = database.get_conn()

    if data.get("owned") is False:
        conn.execute("DELETE FROM items WHERE account_id = ? AND unique_id = ?", (uid, unique_id))
        conn.commit()
        return jsonify({"ok": True})

    count = max(0, int(data.get("count", 1)))

    row = conn.execute(
        "SELECT server_id, data FROM items WHERE account_id = ? AND unique_id = ?",
        (uid, unique_id)
    ).fetchone()

    if row is None:
        conn.execute("INSERT INTO items (account_id, unique_id, data) VALUES (?, ?, ?)",
                     (uid, unique_id, "{}"))
        new_sid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        item_data = {
            "Type": 4,
            "AccountServerId": uid,
            "ServerId": new_sid,
            "UniqueId": unique_id,
            "StackCount": count,
            "IsLocked": False,
        }
        conn.execute("UPDATE items SET data = ? WHERE server_id = ?",
                     (json.dumps(item_data), new_sid))
    else:
        d = json.loads(row["data"])
        d["StackCount"] = count
        conn.execute("UPDATE items SET data = ? WHERE server_id = ?",
                     (json.dumps(d), row["server_id"]))
    conn.commit()
    return jsonify({"ok": True})


@admin_bp.route("/admin/api/items/<int:uid>/bulk", methods=["POST"])
def api_items_bulk(uid):
    data = request.json
    action = data.get("action")

    if action == "add_all":
        item_ids_json = os.path.join(_DATA_DIR, "item_ids.json")
        if not os.path.isfile(item_ids_json):
            return jsonify({"error": "item_ids.json not found"}), 500
        with open(item_ids_json, encoding="utf-8") as f:
            all_ids = json.load(f)

        conn = database.get_conn()
        existing = {
            r[0]: (r[1], r[2]) for r in conn.execute(
                "SELECT unique_id, server_id, data FROM items WHERE account_id = ?", (uid,)
            ).fetchall()
        }
        for item_uid in all_ids:
            if item_uid in existing:
                sid, raw = existing[item_uid]
                d = json.loads(raw)
                if d.get("StackCount", 0) < 9999:
                    d["StackCount"] = 9999
                    conn.execute("UPDATE items SET data = ? WHERE server_id = ?",
                                 (json.dumps(d), sid))
            else:
                conn.execute("INSERT INTO items (account_id, unique_id, data) VALUES (?, ?, ?)",
                             (uid, item_uid, "{}"))
                new_sid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
                item_data = {
                    "Type": 4, "AccountServerId": uid, "ServerId": new_sid,
                    "UniqueId": item_uid, "StackCount": 9999, "IsLocked": False,
                }
                conn.execute("UPDATE items SET data = ? WHERE server_id = ?",
                             (json.dumps(item_data), new_sid))
        conn.commit()

    elif action == "remove_all":
        conn = database.get_conn()
        conn.execute("DELETE FROM items WHERE account_id = ?", (uid,))
        conn.commit()

    return jsonify({"ok": True})


# ─────────────────────────────────────────────
#  大決戦 設定
# ─────────────────────────────────────────────
@admin_bp.route("/admin/api/eliminate_raid")
def api_eliminate_raid():
    from handlers.eliminate_raid import get_config
    cfg = get_config()

    # ボス一覧
    boss_names = []
    raid_json = os.path.join(_DATA_DIR, "eliminate_raid_seasons.json")
    if os.path.isfile(raid_json):
        with open(raid_json, encoding="utf-8") as f:
            raid_data = json.load(f)
        boss_names = raid_data.get("boss_names", [])

    return jsonify({
        "config": cfg,
        "boss_names": boss_names,
    })


@admin_bp.route("/admin/api/eliminate_raid", methods=["POST"])
def api_eliminate_raid_update():
    from handlers.eliminate_raid import get_config, set_config
    data = request.json
    boss_name = data.get("boss_name")

    if not boss_name:
        return jsonify({"error": "boss_name required"}), 400

    # 属性サフィックスを除去してベースネームを取得
    armor_types = ["HeavyArmor", "Unarmed", "LightArmor"]
    base_name = boss_name
    for at in armor_types:
        if base_name.endswith(f"_{at}"):
            base_name = base_name[:-(len(at) + 1)]
            break

    groups = [f"{base_name}_{at}" for at in armor_types]
    set_config("boss_groups", groups)

    # シーズンIDを自動検索
    raid_json = os.path.join(_DATA_DIR, "eliminate_raid_seasons.json")
    if os.path.isfile(raid_json):
        with open(raid_json, encoding="utf-8") as f:
            raid_data = json.load(f)
        matched = [s for s in raid_data.get("seasons", [])
                   if any(base_name in g for g in s.get("BossGroups", []))]
        if matched:
            best = max(matched, key=lambda s: s["SeasonId"])
            set_config("season_id", best["SeasonId"])
            set_config("boss_groups", best["BossGroups"])

    # ロビーキャッシュクリア
    conn = database.get_conn()
    conn.execute("DELETE FROM eliminate_raid_lobby")
    conn.commit()

    return jsonify({"ok": True, "config": get_config()})


# ─────────────────────────────────────────────
#  総力戦 設定
# ─────────────────────────────────────────────
@admin_bp.route("/admin/api/raid")
def api_raid():
    from handlers.raid import get_config
    cfg = get_config()

    boss_names = []
    raid_json = os.path.join(_DATA_DIR, "raid_seasons.json")
    if os.path.isfile(raid_json):
        with open(raid_json, encoding="utf-8") as f:
            raid_data = json.load(f)
        boss_names = raid_data.get("boss_names", [])

    return jsonify({
        "config": cfg,
        "boss_names": boss_names,
    })


@admin_bp.route("/admin/api/raid", methods=["POST"])
def api_raid_update():
    from handlers.raid import get_config as get_raid_config, set_config as set_raid_config
    data = request.json
    boss_name = data.get("boss_name")

    if not boss_name:
        return jsonify({"error": "boss_name required"}), 400

    raid_json = os.path.join(_DATA_DIR, "raid_seasons.json")
    if os.path.isfile(raid_json):
        with open(raid_json, encoding="utf-8") as f:
            raid_data = json.load(f)
        matched = [s for s in raid_data.get("seasons", []) if s.get("BossGroup") == boss_name]
        if not matched:
            matched = [s for s in raid_data.get("seasons", [])
                       if boss_name.lower() in s.get("BossGroup", "").lower()]
        if matched:
            best = max(matched, key=lambda s: s["SeasonId"])
            set_raid_config("season_id", best["SeasonId"])
            set_raid_config("boss_group", best["BossGroup"])
            set_raid_config("raid_unique_id", best.get("RaidUniqueId", get_raid_config().get("raid_unique_id")))
        else:
            set_raid_config("boss_group", boss_name)
    else:
        set_raid_config("boss_group", boss_name)

    # ロビーキャッシュクリア
    conn = database.get_conn()
    conn.execute("DELETE FROM raid_lobby")
    conn.commit()

    return jsonify({"ok": True, "config": get_raid_config()})
