"""
commands.py - サーバーコンソールコマンドシステム

Minecraftサーバーのように、Flask稼働中にコマンドラインからDB操作を行う。
"""

import json
import os
import sys
import threading

import db as database
from models import now_iso

_DIR = os.path.dirname(os.path.abspath(__file__))
_DATA_DIR = os.path.join(_DIR, "data")

# 現在操作対象のアカウントID
_selected_uid: int | None = None


# =====================================================================
#  ヘルパー
# =====================================================================

def _require_uid() -> int | None:
    """選択中のUIDを返す。未選択なら警告を出してNoneを返す。"""
    if _selected_uid is None:
        print("  [!] UIDが選択されていません。先に set-uid <UID> を実行してください。")
        return None
    acc = database.get_account(_selected_uid)
    if acc is None:
        print(f"  [!] UID {_selected_uid} のアカウントが見つかりません。")
        return None
    return _selected_uid


def _fmt_number(n: int) -> str:
    """数値をカンマ区切りで整形"""
    return f"{n:,}"


# =====================================================================
#  give-all コマンド群
# =====================================================================

def cmd_give_all_stage(args: list[str]):
    """全ステージを星3クリア済みにする"""
    uid = _require_uid()
    if uid is None:
        return
    import static_data
    stage_list = static_data.dump_stage_history()
    if not stage_list:
        print("  [!] campaign_stages.json が見つかりません。data_manager.ensure_all() を確認してください。")
        return

    conn = database.get_conn()
    existing = {
        r[0] for r in conn.execute(
            "SELECT stage_id FROM stage_history WHERE account_id = ?", (uid,)
        ).fetchall()
    }
    added = 0
    for s in stage_list:
        sid = s.get("StageUniqueId")
        if sid and sid not in existing:
            conn.execute(
                "INSERT OR IGNORE INTO stage_history (account_id, stage_id, data) VALUES (?, ?, ?)",
                (uid, sid, json.dumps(s))
            )
            added += 1

    # チャプタークリア報酬も補完
    chapter_list = static_data.dump_chapter_rewards()
    existing_ch = {
        r[0] for r in conn.execute(
            "SELECT chapter_id FROM chapter_clear_rewards WHERE account_id = ?", (uid,)
        ).fetchall()
    }
    ch_added = 0
    for ch in chapter_list:
        cid = ch.get("ChapterUniqueId")
        if cid and cid not in existing_ch:
            conn.execute(
                "INSERT OR IGNORE INTO chapter_clear_rewards (account_id, chapter_id, data) VALUES (?, ?, ?)",
                (uid, cid, json.dumps(ch))
            )
            ch_added += 1
    conn.commit()

    total = len(existing) + added
    print(f"  [OK] ステージ全開放完了 (合計: {total}, 新規追加: {added}, チャプター追加: {ch_added})")


def cmd_give_all_item(args: list[str]):
    """全アイテムをStackCount=9999で付与"""
    uid = _require_uid()
    if uid is None:
        return

    item_ids_json = os.path.join(_DATA_DIR, "item_ids.json")
    if not os.path.isfile(item_ids_json):
        print("  [!] item_ids.json が見つかりません。data_manager.ensure_all() を確認してください。")
        return
    with open(item_ids_json, encoding="utf-8") as f:
        all_item_ids = json.load(f)

    max_stack = 9999
    conn = database.get_conn()
    existing = {
        r[0]: (r[1], r[2])
        for r in conn.execute(
            "SELECT unique_id, server_id, data FROM items WHERE account_id = ?", (uid,)
        ).fetchall()
    }
    added = 0
    updated = 0
    for item_uid in all_item_ids:
        if item_uid in existing:
            sid, raw = existing[item_uid]
            d = json.loads(raw)
            if d.get("StackCount", 0) < max_stack:
                d["StackCount"] = max_stack
                conn.execute("UPDATE items SET data = ? WHERE server_id = ?", (json.dumps(d), sid))
                updated += 1
        else:
            conn.execute(
                "INSERT INTO items (account_id, unique_id, data) VALUES (?, ?, ?)",
                (uid, item_uid, "{}")
            )
            new_sid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            item_data = {
                "Type": 4,
                "AccountServerId": uid,
                "ServerId": new_sid,
                "UniqueId": item_uid,
                "StackCount": max_stack,
                "IsLocked": False,
            }
            conn.execute("UPDATE items SET data = ? WHERE server_id = ?", (json.dumps(item_data), new_sid))
            added += 1
    conn.commit()
    print(f"  [OK] 全アイテム付与完了 (新規: {added}, 更新: {updated}, 合計: {len(all_item_ids)})")


def cmd_give_all_chara(args: list[str]):
    """全キャラクターを所持状態・最大スタッツにする"""
    uid = _require_uid()
    if uid is None:
        return

    import static_data
    all_char_ids = static_data.dump_character_unique_ids()
    conn = database.get_conn()
    existing = {}
    for r in conn.execute(
        "SELECT unique_id, server_id, data FROM characters WHERE account_id = ?", (uid,)
    ).fetchall():
        existing[r[0]] = (r[1], r[2])

    max_stats = {
        "Type": 1, "StarGrade": 5, "Level": 90, "Exp": 0,
        "FavorRank": 100, "FavorExp": 0,
        "PublicSkillLevel": 10, "ExSkillLevel": 5,
        "PassiveSkillLevel": 10, "ExtraPassiveSkillLevel": 10,
        "LeaderSkillLevel": 1,
        "IsNew": False, "IsLocked": False, "IsFavorite": False,
        "EquipmentServerIds": [0, 0, 0],
        "PotentialStats": {"1": 0, "2": 0, "3": 0},
        "CostumeUniqueId": 0,
    }

    added = 0
    updated = 0
    for char_uid in all_char_ids:
        if char_uid in existing:
            sid, raw = existing[char_uid]
            d = json.loads(raw)
            changed = False
            for k, v in max_stats.items():
                if d.get(k) != v:
                    d[k] = v
                    changed = True
            if changed:
                conn.execute("UPDATE characters SET data = ? WHERE server_id = ?", (json.dumps(d), sid))
                updated += 1
        else:
            conn.execute(
                "INSERT INTO characters (account_id, unique_id, data) VALUES (?, ?, ?)",
                (uid, char_uid, "{}")
            )
            new_sid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
            char_data = {
                **max_stats,
                "AccountServerId": uid,
                "ServerId": new_sid,
                "UniqueId": char_uid,
            }
            conn.execute("UPDATE characters SET data = ? WHERE server_id = ?", (json.dumps(char_data), new_sid))
            added += 1
    conn.commit()
    print(f"  [OK] 全キャラクター付与完了 (新規: {added}, 更新: {updated}, 合計: {len(all_char_ids)})")


def cmd_give_all_love(args: list[str]):
    """全キャラクターの絆ランクを100にする"""
    uid = _require_uid()
    if uid is None:
        return

    conn = database.get_conn()
    rows = conn.execute(
        "SELECT server_id, data FROM characters WHERE account_id = ?", (uid,)
    ).fetchall()

    updated = 0
    for row in rows:
        d = json.loads(row["data"])
        if d.get("FavorRank", 0) < 100:
            d["FavorRank"] = 100
            d["FavorExp"] = 0
            conn.execute("UPDATE characters SET data = ? WHERE server_id = ?", (json.dumps(d), row["server_id"]))
            updated += 1
    conn.commit()
    print(f"  [OK] 全キャラクター絆ランク100設定完了 (更新: {updated}/{len(rows)})")


def cmd_give_all_story(args: list[str]):
    """メインストーリーを全読了状態にする"""
    uid = _require_uid()
    if uid is None:
        return

    # scenario_ids.json からシナリオIDを読み込み
    scenario_json = os.path.join(_DATA_DIR, "scenario_ids.json")
    if not os.path.isfile(scenario_json):
        print("  [!] scenario_ids.json が見つかりません。data_manager.ensure_all() を確認してください。")
        return

    with open(scenario_json, encoding="utf-8") as f:
        scenario_data = json.load(f)

    conn = database.get_conn()
    ts = now_iso()

    # scenario_history
    existing_scenarios = {
        r[0] for r in conn.execute(
            "SELECT scenario_id FROM scenario_history WHERE account_id = ?", (uid,)
        ).fetchall()
    }
    s_added = 0
    for sid in scenario_data.get("scenario_ids", []):
        if sid not in existing_scenarios:
            data = {"ScenarioUniqueId": sid, "ClearDateTime": ts}
            conn.execute(
                "INSERT OR IGNORE INTO scenario_history (account_id, scenario_id, data) VALUES (?, ?, ?)",
                (uid, sid, json.dumps(data))
            )
            s_added += 1

    # scenario_group_history
    existing_groups = {
        r[0] for r in conn.execute(
            "SELECT group_id FROM scenario_group_history WHERE account_id = ?", (uid,)
        ).fetchall()
    }
    g_added = 0
    for gid in scenario_data.get("group_ids", []):
        if gid not in existing_groups:
            data = {"ScenarioGroupUniqueId": gid, "ClearDateTime": ts, "IsOpen": True}
            conn.execute(
                "INSERT OR IGNORE INTO scenario_group_history (account_id, group_id, data) VALUES (?, ?, ?)",
                (uid, gid, json.dumps(data))
            )
            g_added += 1

    conn.commit()
    print(f"  [OK] メインストーリー全読了完了 (シナリオ追加: {s_added}, グループ追加: {g_added})")


def cmd_give_all_ticket(args: list[str]):
    """全チケットを上限まで付与"""
    uid = _require_uid()
    if uid is None:
        return

    ticket_keys = [
        # 学園交流会
        "AcademyTicket",
        # 指名手配
        "WeekDungeonChaserATicket",
        "WeekDungeonChaserBTicket",
        "WeekDungeonChaserCTicket",
        "ChaserTotalTicket",
        # 特別依頼
        "SchoolDungeonATicket",
        "SchoolDungeonBTicket",
        "SchoolDungeonCTicket",
        "SchoolDungeonTotalTicket",
        # 総力戦
        "RaidTicket",
        # 大決戦
        "EliminateTicketA",
        "EliminateTicketB",
        "EliminateTicketC",
        "EliminateTicketD",
    ]

    currency = database.get_currency(uid)
    cd = currency.get("CurrencyDict", {})
    ut = currency.get("UpdateTimeDict", {})
    ts = now_iso()
    for key in ticket_keys:
        cd[key] = 99
        ut[key] = ts
    database.update_currency(uid, currency)
    print("  [OK] 全チケットを99に設定しました")
    print("    学園交流会 / 指名手配 / 特別依頼 / 総力戦 / 大決戦")


def cmd_give_all_equip(args: list[str]):
    """全装備をTier1~10 x StackCount=999で付与"""
    uid = _require_uid()
    if uid is None:
        return

    equip_ids_json = os.path.join(_DATA_DIR, "equipment_ids.json")
    if not os.path.isfile(equip_ids_json):
        print("  [!] equipment_ids.json が見つかりません。data_manager.ensure_all() を確認してください。")
        return
    with open(equip_ids_json, encoding="utf-8") as f:
        all_equip_ids = json.load(f)

    conn = database.get_conn()
    # 既存の装備を確認 (unique_id, tier) のセットで管理
    existing = set()
    for r in conn.execute("SELECT data FROM equipment WHERE account_id = ?", (uid,)).fetchall():
        d = json.loads(r[0])
        existing.add((d.get("UniqueId", 0), d.get("Tier", 0)))

    added = 0
    for equip_id in all_equip_ids:
        for tier in range(1, 11):
            if (equip_id, tier) in existing:
                continue
            data = {
                "AccountServerId": uid,
                "UniqueId": equip_id,
                "Level": 1,
                "Exp": 0,
                "Tier": tier,
                "StackCount": 999,
                "BoundCharacterServerId": 0,
                "IsLocked": False,
            }
            conn.execute(
                "INSERT INTO equipment (account_id, unique_id, data) VALUES (?, ?, ?)",
                (uid, equip_id, json.dumps(data)),
            )
            added += 1
    conn.commit()
    print(f"  [OK] 全装備付与完了 (追加: {added}, 装備種: {len(all_equip_ids)} x Tier1~10)")


# =====================================================================
#  set-* コマンド群
# =====================================================================

def cmd_set_uid(args: list[str]):
    """操作対象のアカウントUIDを設定"""
    global _selected_uid
    if not args:
        if _selected_uid is not None:
            print(f"  現在の選択UID: {_selected_uid}")
        else:
            print("  [!] 使い方: set-uid <UID>")
        return

    try:
        uid = int(args[0])
    except ValueError:
        print(f"  [!] 無効なUID: {args[0]}")
        return

    acc = database.get_account(uid)
    if acc is None:
        print(f"  [!] UID {uid} のアカウントが見つかりません。")
        return

    _selected_uid = uid
    nickname = acc.get("Nickname", "???")
    level = acc.get("Level", 0)
    print(f"  [OK] UID {uid} を選択 (名前: {nickname}, Lv.{level})")


def cmd_set_rank(args: list[str]):
    """先生ランク(レベル)を設定"""
    uid = _require_uid()
    if uid is None:
        return
    if not args:
        print("  [!] 使い方: set-rank <Level>")
        return

    try:
        level = int(args[0])
    except ValueError:
        print(f"  [!] 無効な値: {args[0]}")
        return

    if level < 1:
        print("  [!] レベルは1以上にしてください。")
        return

    acc = database.get_account(uid)
    acc["Level"] = level
    acc["Exp"] = 0
    database.update_account(uid, acc)

    # 通貨DBのAccountLevelも同期
    currency = database.get_currency(uid)
    currency["AccountLevel"] = level
    database.update_currency(uid, currency)

    print(f"  [OK] 先生ランクを {level} に設定しました。")


def cmd_set_gem(args: list[str]):
    """青輝石の量を設定"""
    uid = _require_uid()
    if uid is None:
        return
    if not args:
        print("  [!] 使い方: set-gem <Amount>")
        return

    try:
        amount = int(args[0])
    except ValueError:
        print(f"  [!] 無効な値: {args[0]}")
        return

    currency = database.get_currency(uid)
    cd = currency.setdefault("CurrencyDict", {})
    old_gem = cd.get("Gem", 0) + cd.get("GemBonus", 0)
    # GemBonus に設定 (無償石)
    cd["GemBonus"] = max(0, amount)
    cd["Gem"] = 0
    currency.setdefault("UpdateTimeDict", {})["GemBonus"] = now_iso()
    currency["UpdateTimeDict"]["Gem"] = now_iso()
    database.update_currency(uid, currency)
    print(f"  [OK] 青輝石: {_fmt_number(old_gem)} → {_fmt_number(amount)}")


def cmd_set_credit(args: list[str]):
    """クレジット(Gold)の量を設定"""
    uid = _require_uid()
    if uid is None:
        return
    if not args:
        print("  [!] 使い方: set-credit <Amount>")
        return

    try:
        amount = int(args[0])
    except ValueError:
        print(f"  [!] 無効な値: {args[0]}")
        return

    currency = database.get_currency(uid)
    cd = currency.setdefault("CurrencyDict", {})
    old = cd.get("Gold", 0)
    cd["Gold"] = max(0, amount)
    currency.setdefault("UpdateTimeDict", {})["Gold"] = now_iso()
    database.update_currency(uid, currency)
    print(f"  [OK] クレジット: {_fmt_number(old)} → {_fmt_number(amount)}")


def cmd_set_ap(args: list[str]):
    """AP(ActionPoint)の量を設定"""
    uid = _require_uid()
    if uid is None:
        return
    if not args:
        print("  [!] 使い方: set-ap <Amount>")
        return

    try:
        amount = int(args[0])
    except ValueError:
        print(f"  [!] 無効な値: {args[0]}")
        return

    currency = database.get_currency(uid)
    cd = currency.setdefault("CurrencyDict", {})
    old = cd.get("ActionPoint", 0)
    cd["ActionPoint"] = max(0, amount)
    currency.setdefault("UpdateTimeDict", {})["ActionPoint"] = now_iso()
    database.update_currency(uid, currency)
    print(f"  [OK] AP: {_fmt_number(old)} → {_fmt_number(amount)}")


def cmd_set_name(args: list[str]):
    """アカウントのニックネームを変更"""
    uid = _require_uid()
    if uid is None:
        return
    if not args:
        print("  [!] 使い方: set-name <NewName>")
        return

    new_name = " ".join(args)
    acc = database.get_account(uid)
    old_name = acc.get("Nickname", "???")
    acc["Nickname"] = new_name
    acc["CallName"] = new_name
    database.update_account(uid, acc)
    print(f"  [OK] ニックネーム変更: {old_name} → {new_name}")


# =====================================================================
#  その他コマンド
# =====================================================================

def cmd_delete(args: list[str]):
    """アカウントデータを完全に削除"""
    uid = _require_uid()
    if uid is None:
        return

    acc = database.get_account(uid)
    nickname = acc.get("Nickname", "???")

    # 確認プロンプト
    print(f"  [!] UID {uid} ({nickname}) のデータを完全に削除します。")
    print(f"      本当に削除しますか？ (yes/no)")
    try:
        confirm = input("  > ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("\n  キャンセルしました。")
        return

    if confirm not in ("yes", "y"):
        print("  キャンセルしました。")
        return

    conn = database.get_conn()
    tables_with_account_id = [
        "currencies", "characters", "items", "equipment", "echelons",
        "cafes", "furniture", "mails", "raid_lobby", "arena", "tutorials",
        "stage_history", "chapter_clear_rewards",
        "scenario_history", "scenario_group_history",
        "momotalk_outlines", "momotalk_choices",
        "attendance_history", "craft_progress",
    ]
    for table in tables_with_account_id:
        conn.execute(f"DELETE FROM {table} WHERE account_id = ?", (uid,))
    conn.execute("DELETE FROM accounts WHERE id = ?", (uid,))
    conn.commit()

    global _selected_uid
    _selected_uid = None
    print(f"  [OK] UID {uid} ({nickname}) のデータを完全に削除しました。")


def cmd_list_uid(args: list[str]):
    """全アカウントのUID一覧を表示"""
    conn = database.get_conn()
    rows = conn.execute("SELECT id, data FROM accounts ORDER BY id").fetchall()
    if not rows:
        print("  アカウントが見つかりません。")
        return

    print(f"  {'UID':>6}  {'ニックネーム':<16}  {'Lv':>4}  {'青輝石':>12}  {'クレジット':>12}")
    print(f"  {'─' * 6}  {'─' * 16}  {'─' * 4}  {'─' * 12}  {'─' * 12}")
    for row in rows:
        acc = json.loads(row["data"])
        uid = row["id"]
        nickname = acc.get("Nickname", "???")
        level = acc.get("Level", 0)

        cur_row = conn.execute("SELECT data FROM currencies WHERE account_id = ?", (uid,)).fetchone()
        gem = 0
        gold = 0
        if cur_row:
            cur = json.loads(cur_row["data"])
            cd = cur.get("CurrencyDict", {})
            gem = cd.get("Gem", 0) + cd.get("GemBonus", 0)
            gold = cd.get("Gold", 0)

        marker = " *" if uid == _selected_uid else ""
        print(f"  {uid:>6}  {nickname:<16}  {level:>4}  {_fmt_number(gem):>12}  {_fmt_number(gold):>12}{marker}")

    print(f"\n  合計: {len(rows)} アカウント")
    if _selected_uid is not None:
        print(f"  (* = 選択中)")


def cmd_set_raid_boss(args: list[str]):
    """大決戦のボスグループを設定"""
    from handlers.eliminate_raid import get_config, set_config

    cfg = get_config()
    if not args:
        print("  [大決戦設定]")
        print(f"    SeasonID:      {cfg.get('season_id')}")
        print(f"    RaidUniqueId:  {cfg.get('raid_unique_id')}")
        print(f"    ボスグループ:")
        for bg in cfg.get("boss_groups", []):
            print(f"      - {bg}")

        # ボス一覧を表示
        raid_json = os.path.join(_DATA_DIR, "eliminate_raid_seasons.json")
        if os.path.isfile(raid_json):
            with open(raid_json, encoding="utf-8") as f:
                raid_data = json.load(f)
            boss_names = raid_data.get("boss_names", [])
            seasons = raid_data.get("seasons", [])
            if boss_names:
                print()
                print("  [利用可能なボス一覧]")
                for name in boss_names:
                    # このボスが登場するシーズンを検索
                    season_ids = []
                    for s in seasons:
                        if any(name in g for g in s.get("BossGroups", [])):
                            season_ids.append(str(s["SeasonId"]))
                    season_str = f" (Season: {', '.join(season_ids[:3])})" if season_ids else ""
                    print(f"    {name}{season_str}")
        print()
        print("  使用例: set-raid-boss Hieronymus_Street")
        return

    base_name = args[0]
    # 3属性を自動生成 (例: Hieronymus_Street → 3つのグループ)
    armor_types = ["HeavyArmor", "Unarmed", "LightArmor"]
    if any(base_name.endswith(f"_{at}") for at in armor_types):
        for at in armor_types:
            if base_name.endswith(f"_{at}"):
                base_name = base_name[: -(len(at) + 1)]
                break
    groups = [f"{base_name}_{at}" for at in armor_types]
    set_config("boss_groups", groups)

    # eliminate_raid_seasons.json から対応する SeasonId を自動検索
    raid_json = os.path.join(_DATA_DIR, "eliminate_raid_seasons.json")
    auto_season = False
    if os.path.isfile(raid_json):
        with open(raid_json, encoding="utf-8") as f:
            raid_data = json.load(f)
        # ボス名にマッチする最新のシーズンを検索
        matched_seasons = []
        for s in raid_data.get("seasons", []):
            if any(base_name in g for g in s.get("BossGroups", [])):
                matched_seasons.append(s)
        if matched_seasons:
            # 最新 (最大SeasonId) を採用
            best = max(matched_seasons, key=lambda s: s["SeasonId"])
            set_config("season_id", best["SeasonId"])
            # BossGroups もExcelの正確な値で上書き
            set_config("boss_groups", best["BossGroups"])
            auto_season = True

    # season_id をオプションで手動指定 (自動検索を上書き)
    if len(args) >= 2:
        try:
            set_config("season_id", int(args[1]))
            auto_season = False
        except ValueError:
            pass

    # DBのロビーキャッシュをクリア (古いシーズンデータを破棄)
    conn = database.get_conn()
    conn.execute("DELETE FROM eliminate_raid_lobby")
    conn.commit()

    cfg = get_config()
    print(f"  [OK] ボスグループを設定しました:")
    for bg in cfg["boss_groups"]:
        print(f"    - {bg}")
    print(f"  SeasonID: {cfg['season_id']}" + (" (自動検出)" if auto_season else ""))
    print(f"  ロビーキャッシュをクリアしました (再ログインで反映)")


def cmd_give_all_memorial(args: list[str]):
    """全生徒のメモリアルロビーを追加"""
    uid = _require_uid()
    if uid is None:
        return

    mem_ids_json = os.path.join(_DATA_DIR, "memory_lobby_ids.json")
    if not os.path.isfile(mem_ids_json):
        print("  [!] memory_lobby_ids.json が見つかりません。data_manager.ensure_all() を確認してください。")
        return
    with open(mem_ids_json, encoding="utf-8") as f:
        all_ids = json.load(f)

    added = database.add_memory_lobbies(uid, all_ids)
    existing = len(database.get_memory_lobbies(uid))
    print(f"  [OK] メモリアルロビー追加完了 (合計: {existing})")


def cmd_give_item(args: list[str]):
    """指定したUnique IDのアイテムを追加"""
    uid = _require_uid()
    if uid is None:
        return
    if len(args) < 2:
        print("  [!] 使い方: give item <UniqueID> <Amount>")
        return

    try:
        unique_id = int(args[0])
        amount = int(args[1])
    except ValueError:
        print(f"  [!] 無効な値: {args[0]} {args[1]}")
        return

    if amount <= 0:
        print("  [!] Amountは1以上にしてください。")
        return

    item = database.add_or_update_item(uid, unique_id, amount)
    print(f"  [OK] アイテム追加: UniqueId={unique_id}, +{amount} → StackCount={item.get('StackCount', 0)}")


def cmd_clear_item(args: list[str]):
    """指定したUnique IDのアイテムを削除"""
    uid = _require_uid()
    if uid is None:
        return
    if not args:
        print("  [!] 使い方: clear item <UniqueID>")
        return

    try:
        unique_id = int(args[0])
    except ValueError:
        print(f"  [!] 無効な値: {args[0]}")
        return

    conn = database.get_conn()
    deleted = conn.execute(
        "DELETE FROM items WHERE account_id = ? AND unique_id = ?", (uid, unique_id)
    ).rowcount
    conn.commit()

    if deleted > 0:
        print(f"  [OK] アイテム削除: UniqueId={unique_id} ({deleted} 行)")
    else:
        print(f"  [!] UniqueId={unique_id} のアイテムが見つかりません。")


def cmd_set_raid(args: list[str]):
    """総力戦のボスグループを設定"""
    from handlers.raid import get_config as get_raid_config, set_config as set_raid_config

    cfg = get_raid_config()
    if not args:
        print("  [総力戦設定]")
        print(f"    SeasonID:      {cfg.get('season_id')}")
        print(f"    RaidUniqueId:  {cfg.get('raid_unique_id')}")
        print(f"    ボスグループ:  {cfg.get('boss_group')}")

        # ボス一覧を表示
        raid_json = os.path.join(_DATA_DIR, "raid_seasons.json")
        if os.path.isfile(raid_json):
            with open(raid_json, encoding="utf-8") as f:
                raid_data = json.load(f)
            boss_names = raid_data.get("boss_names", [])
            seasons = raid_data.get("seasons", [])
            if boss_names:
                print()
                print("  [利用可能なボス一覧]")
                for name in boss_names:
                    season_ids = []
                    for s in seasons:
                        if s.get("BossGroup") == name:
                            season_ids.append(str(s["SeasonId"]))
                    season_str = f" (Season: {', '.join(season_ids[:5])})" if season_ids else ""
                    print(f"    {name}{season_str}")
        print()
        print("  使用例: set-raid Binah")
        print("  使用例: set-raid Binah 90")
        return

    boss_name = args[0]

    # raid_seasons.json からボス名にマッチするシーズンを検索
    raid_json = os.path.join(_DATA_DIR, "raid_seasons.json")
    auto_season = False
    if os.path.isfile(raid_json):
        with open(raid_json, encoding="utf-8") as f:
            raid_data = json.load(f)
        matched_seasons = [s for s in raid_data.get("seasons", []) if s.get("BossGroup") == boss_name]
        if matched_seasons:
            best = max(matched_seasons, key=lambda s: s["SeasonId"])
            set_raid_config("season_id", best["SeasonId"])
            set_raid_config("boss_group", best["BossGroup"])
            set_raid_config("raid_unique_id", best.get("RaidUniqueId", cfg.get("raid_unique_id")))
            auto_season = True
        else:
            # 部分一致も試す
            matched_seasons = [s for s in raid_data.get("seasons", [])
                               if boss_name.lower() in s.get("BossGroup", "").lower()]
            if matched_seasons:
                best = max(matched_seasons, key=lambda s: s["SeasonId"])
                set_raid_config("season_id", best["SeasonId"])
                set_raid_config("boss_group", best["BossGroup"])
                set_raid_config("raid_unique_id", best.get("RaidUniqueId", cfg.get("raid_unique_id")))
                auto_season = True
            else:
                # JSONに無いボスでも直接設定可能
                set_raid_config("boss_group", boss_name)
    else:
        set_raid_config("boss_group", boss_name)

    # season_id を手動指定 (自動検索を上書き)
    if len(args) >= 2:
        try:
            set_raid_config("season_id", int(args[1]))
            auto_season = False
        except ValueError:
            pass

    # DBのロビーキャッシュをクリア (古いシーズンデータを破棄)
    conn = database.get_conn()
    conn.execute("DELETE FROM raid_lobby")
    conn.commit()

    cfg = get_raid_config()
    print(f"  [OK] 総力戦ボスを設定しました:")
    print(f"    ボスグループ: {cfg['boss_group']}")
    print(f"    SeasonID: {cfg['season_id']}" + (" (自動検出)" if auto_season else ""))
    print(f"    RaidUniqueId: {cfg['raid_unique_id']}")
    print(f"  ロビーキャッシュをクリアしました (再ログインで反映)")


def cmd_help(args: list[str]):
    """コマンド一覧を表示"""
    print("""
  ========== コマンド一覧 ==========

  set-uid <UID>          操作するアカウントを選択
  list-uid               全アカウント一覧を表示

  give-all stage         全ステージを星3クリア済みにする
  give-all item          全アイテムを上限(9999)まで付与
  give-all equip         全装備をTier1~10で付与(各999個)
  give-all ticket        全チケット(学園/指名手配/特別依頼/総力戦/大決戦)を99に
  give-all chara         全キャラクターを最大スタッツで付与
  give-all love          全キャラクターの絆ランクを100にする
  give-all story         メインストーリーを全読了にする
  give-all memorial      全メモリアルロビーを解放する

  give item <ID> <Num>   指定UniqueIDのアイテムを追加
  clear item <ID>        指定UniqueIDのアイテムを削除

  set-rank <Level>       先生ランクを設定
  set-gem <Amount>       青輝石の量を設定
  set-credit <Amount>    クレジットの量を設定
  set-ap <Amount>        APの量を設定
  set-name <Name>        ニックネームを変更

  set-raid <name>        総力戦のボスを設定
                         例: set-raid Binah
                         現在の設定を見る: set-raid

  set-raid-boss <name>   大決戦のボスグループを設定
                         例: set-raid-boss Hieronymus_Street
                         現在の設定を見る: set-raid-boss

  delete                 アカウントデータを完全削除
  help                   このヘルプを表示

  ===================================
""")


# =====================================================================
#  コマンドディスパッチャ
# =====================================================================

_COMMANDS: dict[str, callable] = {
    "set-uid": cmd_set_uid,
    "set-rank": cmd_set_rank,
    "set-gem": cmd_set_gem,
    "set-credit": cmd_set_credit,
    "set-ap": cmd_set_ap,
    "set-name": cmd_set_name,
    "give-all": None,  # サブコマンド
    "give": None,      # サブコマンド
    "clear": None,     # サブコマンド
    "set-raid": cmd_set_raid,
    "set-raid-boss": cmd_set_raid_boss,
    "delete": cmd_delete,
    "list-uid": cmd_list_uid,
    "help": cmd_help,
}

_GIVE_ALL_SUBCOMMANDS: dict[str, callable] = {
    "stage": cmd_give_all_stage,
    "item": cmd_give_all_item,
    "equip": cmd_give_all_equip,
    "ticket": cmd_give_all_ticket,
    "chara": cmd_give_all_chara,
    "love": cmd_give_all_love,
    "story": cmd_give_all_story,
    "memorial": cmd_give_all_memorial,
}


def _dispatch(line: str):
    """コマンドラインを解析して実行"""
    parts = line.strip().split()
    if not parts:
        return

    cmd = parts[0].lower()
    args = parts[1:]

    if cmd == "give-all":
        if not args:
            print("  [!] 使い方: give-all <stage|item|chara|love|story|memorial>")
            return
        sub = args[0].lower()
        handler = _GIVE_ALL_SUBCOMMANDS.get(sub)
        if handler is None:
            print(f"  [!] 不明なサブコマンド: {sub}")
            print(f"      有効: {', '.join(_GIVE_ALL_SUBCOMMANDS.keys())}")
            return
        handler(args[1:])
        return

    if cmd == "give":
        if not args:
            print("  [!] 使い方: give item <UniqueID> <Amount>")
            return
        sub = args[0].lower()
        if sub == "item":
            cmd_give_item(args[1:])
        else:
            print(f"  [!] 不明なサブコマンド: {sub}")
            print(f"      有効: item")
        return

    if cmd == "clear":
        if not args:
            print("  [!] 使い方: clear item <UniqueID>")
            return
        sub = args[0].lower()
        if sub == "item":
            cmd_clear_item(args[1:])
        else:
            print(f"  [!] 不明なサブコマンド: {sub}")
            print(f"      有効: item")
        return

    handler = _COMMANDS.get(cmd)
    if handler is None:
        print(f"  [!] 不明なコマンド: {cmd}")
        print(f"      'help' でコマンド一覧を表示")
        return

    handler(args)


# =====================================================================
#  コンソールループ (別スレッドで実行)
# =====================================================================

def _console_loop():
    """stdinからコマンドを読み取り、実行するループ"""
    while True:
        try:
            uid_str = f" (UID:{_selected_uid})" if _selected_uid else ""
            line = input(f"ba-server{uid_str}> ")
        except (EOFError, KeyboardInterrupt):
            print("\n[Console] Ctrl+C で終了します。")
            os._exit(0)

        if not line.strip():
            continue

        try:
            _dispatch(line)
        except Exception as e:
            print(f"  [ERROR] コマンド実行エラー: {e}")


def start_console():
    """コンソールをバックグラウンドスレッドで起動"""
    t = threading.Thread(target=_console_loop, daemon=True, name="ConsoleThread")
    t.start()
    return t
