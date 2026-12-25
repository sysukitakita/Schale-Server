"""handlers/character.py - キャラクター強化プロトコルのハンドラ群"""

from models import now_ticks
import db as database

PROTOCOL_CHARACTER_LIST         = 2000
PROTOCOL_CHARACTER_TRANSCENDENCE = 2001
PROTOCOL_CHARACTER_EXP_GROWTH  = 2002
PROTOCOL_CHARACTER_FAVOR_GROWTH = 2003
PROTOCOL_CHARACTER_SKILL_LEVEL = 2004
PROTOCOL_CHARACTER_SET_FAVORITES = 2008
EQUIPMENT_EQUIP = 3002
EQUIPMENT_LIST  = 3000
EQUIPMENT_LEVEL = 3003
EQUIPMENT_TIER  = 3004
ITEM_LIST       = 4000
ITEM_CONSUME    = 4002
ECHELON_LIST    = 5000
ECHELON_SAVE    = 5001


def _resp_base():
    return {
        "ServerTimeTicks": now_ticks(),
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def handle_character_list(req: dict, account_id: int) -> dict:
    r = _resp_base()
    r["CharacterDBs"] = database.get_characters(account_id)
    return r


def handle_transcendence(req: dict, account_id: int) -> dict:
    """星上げ (神秘解放)"""
    char_id = req.get("TargetCharacterServerId")
    characters = database.get_characters(account_id)
    target = next((c for c in characters if c.get("ServerId") == char_id), None)
    if target:
        target["StarGrade"] = min(target.get("StarGrade", 1) + 1, 5)
        database.update_character(char_id, target)
    r = _resp_base()
    r["CharacterDB"] = target
    r["ParcelResultDB"] = None
    return r


def handle_exp_growth(req: dict, account_id: int) -> dict:
    """レベルアップ"""
    char_id = req.get("TargetCharacterServerId")
    characters = database.get_characters(account_id)
    target = next((c for c in characters if c.get("ServerId") == char_id), None)
    if target:
        target["Level"] = min(target.get("Level", 1) + 10, 90)
        database.update_character(char_id, target)
    r = _resp_base()
    r["CharacterDB"] = target
    r["LevelUpEffect"] = None
    r["ParcelResultDB"] = None
    return r


def handle_set_favorites(req: dict, account_id: int) -> dict:
    """お気に入り設定"""
    r = _resp_base()
    r["CharacterDBs"] = []
    return r


def handle_equipment_list(req: dict, account_id: int) -> dict:
    r = _resp_base()
    r["EquipmentDBs"] = database.get_equipment(account_id)
    return r


def handle_equipment_equip(req: dict, account_id: int) -> dict:
    """Protocol 3002 - Equipment_Equip (装備品を装備する)"""
    char_server_id = req.get("CharacterServerId", 0)
    equip_server_id = req.get("EquipmentServerId", 0)
    slot_index = req.get("SlotIndex", 0)

    # 元のスタック装備を取得
    original = database.get_equipment_by_server_id(equip_server_id)
    if not original:
        r = _resp_base()
        r["CharacterDB"] = None
        r["EquipmentDBs"] = []
        return r

    # スタックから1個減らす
    original["StackCount"] = original.get("StackCount", 1) - 1
    if original["StackCount"] <= 0:
        database.delete_equipment(equip_server_id)
        original["StackCount"] = 0
    else:
        database.update_equipment(equip_server_id, original)

    # 新しい装備レコード (StackCount=1, キャラにバインド) を作成
    new_equip = database.add_equipment(
        account_id, original["UniqueId"],
        tier=original.get("Tier", 1), stack_count=1,
    )
    new_equip["BoundCharacterServerId"] = char_server_id
    new_equip["Level"] = original.get("Level", 1)
    new_equip["Exp"] = original.get("Exp", 0)
    database.update_equipment(new_equip["ServerId"], new_equip)

    # キャラの EquipmentServerIds[SlotIndex] を更新
    characters = database.get_characters(account_id)
    target_char = next((c for c in characters if c.get("ServerId") == char_server_id), None)
    if target_char:
        eids = target_char.get("EquipmentServerIds", [0, 0, 0])
        while len(eids) < 3:
            eids.append(0)
        eids[slot_index] = new_equip["ServerId"]
        target_char["EquipmentServerIds"] = eids
        database.update_character(char_server_id, target_char)

    r = _resp_base()
    r["CharacterDB"] = target_char
    r["EquipmentDBs"] = [new_equip, original]
    return r


def handle_item_list(req: dict, account_id: int) -> dict:
    raw_items = database.get_items(account_id)
    item_dbs = [
        {"Type": 4, "ServerId": i["ServerId"], "UniqueId": i["UniqueId"], "StackCount": i["StackCount"]}
        for i in raw_items
    ]
    return {
        "ItemDBs": item_dbs,
        "ExpiryItemDBs": [],
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


def handle_equipment_level_up(req: dict, account_id: int) -> dict:
    """Protocol 3003 - Equipment_LevelUp (装備レベルアップ)"""
    import json
    conn = database.get_conn()
    target_sid = req.get("TargetServerId", 0)
    consumed = {}

    # 装備を取得
    row = conn.execute("SELECT data FROM equipment WHERE server_id = ?", (target_sid,)).fetchone()
    if not row:
        r = _resp_base()
        r["EquipmentDB"] = None
        r["AccountCurrencyDB"] = database.get_currency(account_id)
        r["ConsumeResultDB"] = {"UsedItemServerIdAndRemainingCounts": {}}
        return r
    equip = json.loads(row["data"])

    # レベルアップ (簡易: レベルを1上げる)
    equip["Level"] = equip.get("Level", 0) + 1

    # 素材アイテム消費 (ConsumeRequestDB)
    consume_db = req.get("ConsumeRequestDB", {})
    if consume_db:
        for sid_str, count in consume_db.get("ConsumeItemServerIdAndCounts", {}).items():
            sid = int(sid_str)
            item_row = conn.execute("SELECT data FROM items WHERE server_id = ?", (sid,)).fetchone()
            if item_row:
                item = json.loads(item_row["data"])
                item["StackCount"] = max(0, item.get("StackCount", 0) - count)
                conn.execute("UPDATE items SET data = ? WHERE server_id = ?",
                             (json.dumps(item), sid))
                consumed[sid_str] = item["StackCount"]

    # ConsumeServerIds (装備を素材として消費)
    for consume_sid in req.get("ConsumeServerIds", []) or []:
        conn.execute("DELETE FROM equipment WHERE server_id = ?", (consume_sid,))

    conn.execute("UPDATE equipment SET data = ? WHERE server_id = ?",
                 (json.dumps(equip), target_sid))
    conn.commit()

    # ゴールド消費
    currency = database.get_currency(account_id)
    gold_cost = req.get("ConsumeGoldAmount", 0)
    if gold_cost > 0:
        cd = currency.setdefault("CurrencyDict", {})
        cd["Gold"] = max(0, cd.get("Gold", 0) - gold_cost)
        database.update_currency(account_id, currency)
        currency = database.get_currency(account_id)

    r = _resp_base()
    r["EquipmentDB"] = equip
    r["AccountCurrencyDB"] = currency
    r["ConsumeResultDB"] = {"UsedItemServerIdAndRemainingCounts": consumed}
    return r


def handle_equipment_batch_growth(req: dict, account_id: int) -> dict:
    """Protocol 3006 - Equipment_BatchGrowth (装備強化/ティアアップ一括)"""
    import json
    conn = database.get_conn()
    growth_reqs = req.get("EquipmentBatchGrowthRequestDBs", [])
    updated_equips = []
    consumed = {}  # server_id → remaining_count

    for gr in growth_reqs:
        target_sid = gr.get("TargetServerId", 0)
        after_tier = gr.get("AfterTier")
        after_level = gr.get("AfterLevel")
        after_exp = gr.get("AfterExp")

        # 装備を取得して更新
        row = conn.execute("SELECT data FROM equipment WHERE server_id = ?", (target_sid,)).fetchone()
        if not row:
            continue
        equip = json.loads(row["data"])
        if after_tier is not None:
            equip["Tier"] = after_tier
        if after_level is not None:
            equip["Level"] = after_level
        if after_exp is not None:
            equip["Exp"] = after_exp
        conn.execute("UPDATE equipment SET data = ? WHERE server_id = ?",
                     (json.dumps(equip), target_sid))
        updated_equips.append(equip)

        # 素材アイテム消費 (ダンプ準拠: ConsumeItemServerIdAndCounts)
        for consume in gr.get("ConsumeRequestDBs", []):
            c_sid = consume.get("ConsumeItemServerIdAndCounts", {})
            for sid_str, count in c_sid.items():
                sid = int(sid_str)
                item_row = conn.execute("SELECT data FROM items WHERE server_id = ?", (sid,)).fetchone()
                if item_row:
                    item = json.loads(item_row["data"])
                    item["StackCount"] = max(0, item.get("StackCount", 0) - count)
                    conn.execute("UPDATE items SET data = ? WHERE server_id = ?",
                                 (json.dumps(item), sid))
                    consumed[str(sid)] = item["StackCount"]

    conn.commit()

    currency = database.get_currency(account_id)
    r = _resp_base()
    r["EquipmentDBs"] = updated_equips
    r["GearDB"] = None
    r["ParcelResultDB"] = {
        "AccountCurrencyDB": currency,
        "ItemDBs": {},
        "CharacterDBs": [],
    }
    r["ConsumeResultDB"] = {"UsedItemServerIdAndRemainingCounts": consumed}
    return r


def handle_item_consume(req: dict, account_id: int) -> dict:
    """アイテム使用 (APポーション等)"""
    currency = database.get_currency(account_id)
    r = _resp_base()
    r["ParcelResultDB"] = {
        "AccountCurrencyDB": currency,
        "ItemDBs": {},
        "CharacterDBs": {},
    }
    return r


def handle_echelon_list(req: dict, account_id: int) -> dict:
    r = _resp_base()
    r["EchelonDBs"] = database.get_echelons(account_id)
    return r


def handle_echelon_save(req: dict, account_id: int) -> dict:
    """部隊編成の保存"""
    echelon_db = req.get("EchelonDB", {})
    echelon_type = echelon_db.get("EchelonType", 1)
    database.save_echelon(account_id, echelon_type, echelon_db)
    r = _resp_base()
    r["EchelonDB"] = echelon_db
    return r


def handle_unlock_weapon(req: dict, account_id: int) -> dict:
    """Protocol 2005 - Character_UnlockWeapon (固有武器解放)"""
    char_server_id = req.get("TargetCharacterServerId", 0)
    # 既に解放済みならそのまま返す
    existing = database.get_weapon_by_character(account_id, char_server_id)
    if existing:
        r = _resp_base()
        r["WeaponDB"] = existing
        return r
    # キャラ情報を取得して UniqueId をそのまま武器IDとして使用
    characters = database.get_characters(account_id)
    target = next((c for c in characters if c.get("ServerId") == char_server_id), None)
    unique_id = target["UniqueId"] if target else 0
    weapon = database.add_weapon(account_id, unique_id, char_server_id)
    r = _resp_base()
    r["WeaponDB"] = weapon
    return r


def handle_weapon_exp_growth(req: dict, account_id: int) -> dict:
    """Protocol 2006 - Character_WeaponExpGrowth (固有武器レベルアップ)"""
    char_server_id = req.get("TargetCharacterServerId", 0)
    weapon = database.get_weapon_by_character(account_id, char_server_id)
    if weapon:
        weapon["Level"] = min(weapon.get("Level", 1) + 10, 50)
        database.update_weapon(weapon["ServerId"], weapon)
    currency = database.get_currency(account_id)
    r = _resp_base()
    r["ParcelResultDB"] = {
        "AccountCurrencyDB": currency,
        "WeaponDBs": [weapon] if weapon else [],
        "ItemDBs": {},
        "EquipmentDBs": [],
    }
    return r


def handle_weapon_transcendence(req: dict, account_id: int) -> dict:
    """Protocol 2007 - Character_WeaponTranscendence (固有武器星上げ)"""
    char_server_id = req.get("TargetCharacterServerId", 0)
    weapon = database.get_weapon_by_character(account_id, char_server_id)
    if weapon:
        weapon["StarGrade"] = min(weapon.get("StarGrade", 1) + 1, 5)
        database.update_weapon(weapon["ServerId"], weapon)
    currency = database.get_currency(account_id)
    r = _resp_base()
    r["ParcelResultDB"] = {
        "AccountCurrencyDB": currency,
        "WeaponDBs": [weapon] if weapon else [],
        "ItemDBs": {},
    }
    return r


HANDLERS = {
    PROTOCOL_CHARACTER_LIST:         handle_character_list,
    PROTOCOL_CHARACTER_TRANSCENDENCE: handle_transcendence,
    PROTOCOL_CHARACTER_EXP_GROWTH:   handle_exp_growth,
    PROTOCOL_CHARACTER_FAVOR_GROWTH: lambda req, aid: {**_resp_base(), "CharacterDB": None, "ParcelResultDB": None},
    PROTOCOL_CHARACTER_SKILL_LEVEL:  lambda req, aid: {**_resp_base(), "CharacterDB": None, "ParcelResultDB": None},
    2005: handle_unlock_weapon,                                                              # Character_UnlockWeapon
    2006: handle_weapon_exp_growth,                                                          # Character_WeaponExpGrowth
    2007: handle_weapon_transcendence,                                                       # Character_WeaponTranscendence
    PROTOCOL_CHARACTER_SET_FAVORITES: handle_set_favorites,
    2009: lambda req, aid: {**_resp_base(), "CharacterDB": None},                            # SetCostume
    2010: lambda req, aid: {**_resp_base(), "CharacterDBs": [], "ParcelResultDB": None},    # BatchSkillLevelUpdate
    2011: lambda req, aid: {**_resp_base(), "CharacterDB": None, "ParcelResultDB": None},  # PotentialGrowth
    EQUIPMENT_LIST:  handle_equipment_list,
    3001: lambda req, aid: {**_resp_base(), "ParcelResultDB": None},                        # Equipment_Sell
    EQUIPMENT_EQUIP: handle_equipment_equip,
    EQUIPMENT_LEVEL: handle_equipment_level_up,
    EQUIPMENT_TIER:  handle_equipment_level_up,  # TierUp も同じ構造で処理
    3005: lambda req, aid: {**_resp_base(), "EquipmentDB": None},  # Equipment_Lock
    3006: handle_equipment_batch_growth,                                                     # Equipment_BatchGrowth
    ITEM_LIST:       handle_item_list,
    4001: lambda req, aid: {**_resp_base(), "ParcelResultDB": None},  # Item_Sell
    ITEM_CONSUME:    handle_item_consume,
    4003: lambda req, aid: {**_resp_base(), "ItemDB": None},         # Item_Lock
    4004: lambda req, aid: {**_resp_base(), "ParcelResultDB": None},  # Item_BulkConsume
    4005: lambda req, aid: {**_resp_base(), "ParcelResultDB": None},  # Item_SelectTicket
    ECHELON_LIST:    handle_echelon_list,
    ECHELON_SAVE:    handle_echelon_save,
    5002: lambda req, aid: {**_resp_base(), "EchelonPresetDBs": []},  # Echelon_PresetList
    5003: lambda req, aid: {**_resp_base(), "EchelonPresetDB": None}, # Echelon_PresetSave
    5004: lambda req, aid: _resp_base(),                               # Echelon_PresetGroupRename
}
