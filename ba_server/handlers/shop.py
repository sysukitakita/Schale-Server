"""
handlers/shop.py
ショップ/ガチャ系プロトコルのハンドラ群。
"""

import random
from models import now_ticks, now_iso, make_character_db
import db as database
from _hardcoded_data import (
    _SHOP_PRODUCTS, _SHOP_SPECIAL_PRODUCTS, _SHOP_SPECIAL_EXTRAS
)
from shop_data import get_parcel as _get_parcel, get_cost as _get_cost

# CurrencyDBSchema Id -> CurrencyDict キー名 (make_currency_db と一致)
_CURRENCY_ID_TO_KEY: dict[int, str] = {
    1:  "Gold",
    2:  "Gem",
    3:  "GemPaid",
    4:  "GemBonus",
    5:  "ActionPoint",
    6:  "AcademyTicket",
    7:  "ArenaTicket",
    8:  "RaidTicket",
    9:  "WeekDungeonChaserATicket",
    12: "WeekDungeonChaserBTicket",
    13: "WeekDungeonChaserCTicket",
    14: "SchoolDungeonATicket",
    15: "SchoolDungeonBTicket",
    16: "SchoolDungeonCTicket",
    17: "TimeAttackDungeonTicket",
    18: "MasterCoin",
    19: "WorldRaidTicketA",
    20: "WorldRaidTicketB",
    21: "WorldRaidTicketC",
    22: "ChaserTotalTicket",
    23: "SchoolDungeonTotalTicket",
    24: "EliminateTicketA",
    25: "EliminateTicketB",
    26: "EliminateTicketC",
    27: "EliminateTicketD",
    28: "CafeSummonTicket1",
    29: "CafeSummonTicket2",
}

# BeforehandGacha (ビフォアハンドガチャ) のスナップショット
# { account_id: { "snapshots": [[id,...], [id,...]], "saved_index": int } }
_beforehand_state: dict = {}

# ピックアップ選択ガチャ — 選択状態
# { account_id: { shop_recruit_id: char_unique_id } }
_pickup_selection: dict = {}

# 呼び出しポイント (UniqueId=70184) — 1回ガチャ = +1pt / 交換コスト
_RECRUIT_COIN_UID = 70184
_RECRUIT_COIN_EXCHANGE_COST = 200

# Protocol IDs
PROTOCOL_SHOP_LIST         = 10002
PROTOCOL_SHOP_BUY_GACHA3   = 10008
PROTOCOL_SHOP_GACHA_RECRUIT_LIST = 10006
PROTOCOL_SHOP_BUY_AP       = 10009

# ─────────────────────────────────────────────
#  ガチャ設定
# ─────────────────────────────────────────────
# 実際のゲームから読んだ代表的なキャラUID (グローバル/JP共通の例)
_SSR_CHARS = [10000, 10001, 10002, 10003, 10004, 10005]  # 仮のSSRキャラID
_SR_CHARS  = [20000, 20001, 20002, 20003, 20004]
_R_CHARS   = [30000, 30001, 30002, 30003, 30004, 30005]

# ガチャ確率 (1000分率)
_SSR_RATE = 25   # 2.5%
_SR_RATE  = 185  # 18.5%


def _do_single_pull(pickup_char_id: int = 0, is_pickup: bool = False) -> dict:
    """1回分のガチャを実行して GachaResult 形式の dict を返す"""
    roll = random.randint(0, 999)
    star_grade = 1
    char_id = random.choice(_R_CHARS)

    if roll < _SSR_RATE:
        star_grade = 3
        if is_pickup and pickup_char_id and random.random() < 0.5:
            char_id = pickup_char_id
        else:
            char_id = random.choice(_SSR_CHARS)
    elif roll < _SSR_RATE + _SR_RATE:
        star_grade = 2
        char_id = random.choice(_SR_CHARS)

    return {
        "CharacterId": char_id,
        "IsNew": False,
        "StoneId": 0,
        "StoneAmount": 1 if star_grade < 3 else 0,
        "StarGrade": star_grade,
    }


# リフレッシュカテゴリの設定 (ShopGroupType と 週次フラグ)
# cat=?/0: grp=1 daily, cat=10: grp=4 daily, cat=36: grp=9 daily, cat=37: grp=9 weekly
_CAT_REFRESH_INFO = {
    0:  {'ShopGroupType': 1, 'weekly': False},
    10: {'ShopGroupType': 4, 'weekly': False},
    36: {'ShopGroupType': 9, 'weekly': False},
    37: {'ShopGroupType': 9, 'weekly': True},
}
# ShopGroupType → カテゴリリストの逆引き
_GROUP_TO_CATS = {1: [0], 4: [10], 9: [36, 37]}


def _next_reset(weekly: bool = False) -> str:
    """次のリセット時刻 (毎日または毎週日曜 4:00 AM JST)"""
    from datetime import datetime, timezone, timedelta
    jst = timezone(timedelta(hours=9))
    now = datetime.now(jst)
    t = now.replace(hour=4, minute=0, second=0, microsecond=0)
    if weekly:
        days = (6 - t.weekday()) % 7
        if days == 0 and now >= t:
            days = 7
        t += timedelta(days=days)
    else:
        if now >= t:
            t += timedelta(days=1)
    return t.strftime('%Y-%m-%dT%H:%M:%S')


def _last_reset() -> str:
    """直近のリセット時刻 (4:00 AM JST)"""
    from datetime import datetime, timezone, timedelta
    jst = timezone(timedelta(hours=9))
    now = datetime.now(jst)
    t = now.replace(hour=4, minute=0, second=0, microsecond=0)
    if now < t:
        t -= timedelta(days=1)
    return t.strftime('%Y-%m-%dT%H:%M:%S')


def _daily_rotation_products(n: int = 6) -> list:
    """日付シードでローテーション商品をn個選びDisplayOrderを振り直す"""
    import random
    from datetime import date
    rng = random.Random(date.today().toordinal())
    pool = list(_SHOP_SPECIAL_PRODUCTS)
    rng.shuffle(pool)
    return [dict(p, DisplayOrder=i + 1) for i, p in enumerate(pool[:n])]


def _make_refresh_shop_info(category: int) -> dict:
    """リフレッシュ系カテゴリの ShopInfo を動的生成"""
    info = _CAT_REFRESH_INFO.get(category, {'ShopGroupType': 1, 'weekly': False})
    prods = list(_SHOP_SPECIAL_PRODUCTS) if category == 0 else _SHOP_PRODUCTS.get(category, [])
    si = {
        'ManualRefreshCount': 0,
        'IsRefresh': True,
        'ShopGroupType': info['ShopGroupType'],
        'NextAutoRefreshDate': _next_reset(info['weekly']),
        'LastAutoRefreshDate': _last_reset(),
        'ShopProductList': prods,
    }
    if category != 0:
        si['Category'] = category
    return si


def handle_shop_list(req: dict, account_id: int) -> dict:
    """Protocol 10002 - Shop_List"""
    category_list = req.get("CategoryList") or [4]

    _AP_PRODUCT = {
        "ShopExcelId": 21, "Category": 4, "DisplayOrder": 20,
        "PurchaseCountLimit": 20, "ProductType": 1,
    }
    _CAFE_PRODUCTS = [
        {"ShopExcelId": 201, "Category": 38, "DisplayOrder": 1, "PurchaseCountLimit": 1, "ProductType": 1},
        {"ShopExcelId": 202, "Category": 38, "DisplayOrder": 1, "PurchaseCountLimit": 1, "ProductType": 1},
    ]

    shop_infos = []
    for category in category_list:
        if category == 4:
            shop_infos.append({"Category": 4, "ShopProductList": [_AP_PRODUCT]})
        elif category == 38:
            shop_infos.append({"Category": 38, "ShopProductList": _CAFE_PRODUCTS})
        elif category == 27:
            shop_infos.append({"Category": 27, "ShopProductList": [
                {"ShopExcelId": 100, "Category": 27, "DisplayOrder": 1,
                 "PurchaseCountLimit": 0, "ProductType": 1},
            ]})
        elif category == 28:
            shop_infos.append({"Category": 28, "ShopProductList": [
                {"ShopExcelId": 101, "Category": 28, "DisplayOrder": 1,
                 "PurchaseCountLimit": 0, "ProductType": 1},
            ]})
        elif category == 21:
            shop_infos.append({'Category': 21, 'ShopProductList': _SHOP_PRODUCTS.get(21, [])})
        elif category in _CAT_REFRESH_INFO:
            shop_infos.append(_make_refresh_shop_info(category))
        elif category in _SHOP_PRODUCTS:
            shop_infos.append({"Category": category, "ShopProductList": _SHOP_PRODUCTS[category]})
        else:
            shop_infos.append({"Category": category, "ShopProductList": []})

    return {
        "Protocol": PROTOCOL_SHOP_LIST,
        "ShopInfos": shop_infos,
        "ShopEligmaHistoryDBs": [],
        "ServerNotification": 8,
    }


def _lookup_product(shop_excel_id: int) -> dict:
    """ShopExcelId からプロダクト情報を逆引き"""
    for prods in _SHOP_PRODUCTS.values():
        for p in prods:
            if p.get('ShopExcelId') == shop_excel_id:
                return p
    for p in _SHOP_SPECIAL_PRODUCTS:
        if p.get('ShopExcelId') == shop_excel_id:
            return p
    return {}


def handle_buy_merchandise(req: dict, account_id: int) -> dict:
    """Protocol 10000 / 10007 - Shop_BuyMerchandise / Shop_BuyRefreshMerchandise"""
    # 10007 は ShopUniqueIds (配列), 10000 は ShopUniqueId (単数)
    ids = req.get('ShopUniqueIds')
    if ids and isinstance(ids, list) and ids:
        shop_unique_id = ids[0]
    else:
        shop_unique_id = req.get('ShopUniqueId', 0)

    purchase_count = max(1, req.get('PurchaseCount', 1))
    print(f"[BUY] ShopUniqueId={shop_unique_id} PurchaseCount={req.get('PurchaseCount')} → purchase_count={purchase_count}")
    currency = database.get_currency(account_id)
    prod = _lookup_product(shop_unique_id)
    prod_db = {
        'ShopExcelId': shop_unique_id,
        'DisplayOrder': prod.get('DisplayOrder', 1),
        'PurchaseCount': purchase_count,
        'PurchaseCountLimit': prod.get('PurchaseCountLimit', 1),
        'ProductType': prod.get('ProductType', 1),
    }
    if 'Category' in prod:
        prod_db['Category'] = prod['Category']

    # ── コスト減算 ─────────────────────────────────────────────────
    item_dbs: dict = {}
    display_sequence: list = []
    parcel_for_mission: list = []
    consume_result: dict = {}

    cost_info = _get_cost(shop_unique_id)
    if cost_info:
        cost_type, cost_id, cost_amount = cost_info
        total_cost = cost_amount * purchase_count
        if total_cost > 0:
            if cost_type == 2:  # Currency (ParcelType=2)
                key = _CURRENCY_ID_TO_KEY.get(cost_id)
                if key:
                    cd = currency.setdefault('CurrencyDict', {})
                    if key == 'Gem':
                        # GemBonus を先に消費し、不足分を Gem から補う
                        bonus = cd.get('GemBonus', 0)
                        if bonus >= total_cost:
                            cd['GemBonus'] = bonus - total_cost
                        else:
                            cd['GemBonus'] = 0
                            remain = total_cost - bonus
                            cd['Gem'] = max(0, cd.get('Gem', 0) - remain)
                    else:
                        cd[key] = max(0, cd.get(key, 0) - total_cost)
                    database.update_currency(account_id, currency)
                    currency = database.get_currency(account_id)
            elif cost_type == 4:  # Item (ParcelType=4)
                cost_item = database.add_or_update_item(account_id, cost_id, -total_cost)
                csid = str(cost_item.get('ServerId', 0))
                item_dbs[csid] = {
                    'Type': 4,
                    'ServerId': cost_item.get('ServerId', 0),
                    'UniqueId': cost_id,
                    'StackCount': cost_item.get('StackCount', 0),
                }
                consume_result = {'UsedItemServerIdAndRemainingCounts': {csid: cost_item.get('StackCount', 0)}}

    # ── 報酬付与 → DisplaySequence / ItemDBs ─────────────────────
    parcel_info = _get_parcel(shop_unique_id)
    if parcel_info:
        parcel_type, parcel_id, amount = parcel_info
        total_reward = amount * purchase_count

        if parcel_type == 4:  # Item
            reward_item = database.add_or_update_item(account_id, parcel_id, total_reward)
            rsid = str(reward_item.get('ServerId', 0))
            item_dbs[rsid] = {
                'Type': 4,
                'ServerId': reward_item.get('ServerId', 0),
                'UniqueId': parcel_id,
                'StackCount': reward_item.get('StackCount', 0),
            }
        elif parcel_type == 2:  # Currency reward
            key = _CURRENCY_ID_TO_KEY.get(parcel_id)
            if key:
                cd = currency.setdefault('CurrencyDict', {})
                cd[key] = cd.get(key, 0) + total_reward
                currency.setdefault('UpdateTimeDict', {})[key] = now_iso()
                database.update_currency(account_id, currency)
                currency = database.get_currency(account_id)
        print(f"[BUY] total_reward={total_reward} parcel=({parcel_type},{parcel_id}) key={_CURRENCY_ID_TO_KEY.get(parcel_id) if parcel_type==2 else 'item'}")

        entry = {
            'Key': {'Type': parcel_type, 'Id': parcel_id},
            'Amount': total_reward,
            'Multiplier': {'rawValue': 10000},
            'Probability': {'rawValue': 10000},
        }
        display_sequence.append(entry)
        parcel_for_mission.append(entry)

    return {
        'AccountCurrencyDB': currency,
        'ConsumeResultDB': consume_result,
        'ParcelResultDB': {
            'AccountCurrencyDB': currency,
            'ItemDBs': item_dbs,
            'DisplaySequence': display_sequence,
            'ParcelForMission': parcel_for_mission,
        },
        'ShopProductDB': prod_db,
        'MissionProgressDBs': [],
        'ServerTimeTicks': now_ticks(),
        'ServerNotification': 8,
    }


def handle_shop_refresh(req: dict, account_id: int) -> dict:
    """Protocol 10003 - Shop_Refresh (手動リフレッシュ)"""
    group_type = req.get('ShopGroupType', 0)
    currency = database.get_currency(account_id)
    cats = _GROUP_TO_CATS.get(group_type, [])
    shop_infos = [_make_refresh_shop_info(cat) for cat in cats]
    return {
        'AccountCurrencyDB': currency,
        'ShopInfos': shop_infos,
        'ServerNotification': 8,
    }


def handle_gacha_recruit_list(req: dict, account_id: int) -> dict:
    """Protocol 10006 - Shop_GachaRecruitList"""
    return {
        "ShopFreeRecruitHistoryDBs": [],
        "ServerTimeTicks": now_ticks(),
    }


def handle_buy_gacha3(req: dict, account_id: int) -> dict:
    """
    Protocol 10008 - Shop_BuyGacha3 (1回/10回ガチャ共通)

    公式レスポンス構造:
      GachaResults: [{CharacterId, Stone:{Type,ServerId,UniqueId=23,StackCount}} | {CharacterId, Character}]
      AcquiredItems: [{Type,ServerId,UniqueId,StackCount}] ← 変動した全アイテムの新しい合計
      GemBonusRemain: <消費後の残GemBonus>
      PickupFirstGetHistoryDBs: []
      UpdateTime: ISO timestamp
    """
    import static_data

    # ── 回数・コスト種別判定 ────────────────────────────────────────
    # Cost.ParcelInfos[0]:
    #   Key.Type=2 (Currency), Key.Id=4 (GemBonus): 石消費 — Amount: 120=1回, 1200=10回
    #   Key.Type=4 (Item), Key.Id=<ticket_uid>: チケット消費 — Amount=1 (10連チケット)
    cost_amount = 0
    cost_key_type = 0
    cost_key_id = 0
    parcel_infos = req.get("Cost", {}).get("ParcelInfos", [])
    if parcel_infos:
        cost_amount = parcel_infos[0].get("Amount", 0)
        cost_key = parcel_infos[0].get("Key", {})
        cost_key_type = cost_key.get("Type", 2)
        cost_key_id = cost_key.get("Id", 4)

    is_ticket = (cost_key_type == 4)  # Type=4 はアイテム (チケット)

    if is_ticket:
        # チケット使用: 10連固定、石は消費しない
        pull_count = 10
        # チケットアイテムを消費
        database.add_or_update_item(account_id, cost_key_id, -cost_amount)
    else:
        # 石消費
        pull_count = max(1, cost_amount // 120) if cost_amount > 0 else 10

    # ── コスト消費 (石消費の場合のみ) ──────────────────────────────
    currency = database.get_currency(account_id)
    cd = currency.setdefault("CurrencyDict", {})
    gem_bonus = cd.get("GemBonus", 0)
    gem_paid  = cd.get("GemPaid", 0)

    if not is_ticket and cost_amount > 0:
        if gem_bonus >= cost_amount:
            cd["GemBonus"] = gem_bonus - cost_amount
        else:
            cd["GemBonus"] = 0
            cd["GemPaid"] = max(0, gem_paid - (cost_amount - gem_bonus))
        cd["Gem"] = cd["GemPaid"] + cd["GemBonus"]
        database.update_currency(account_id, currency)
        currency = database.get_currency(account_id)
        cd = currency.get("CurrencyDict", {})

    gem_bonus_remain = cd.get("GemBonus", 0)

    # ── キャラクタープール ─────────────────────────────────────────
    char_pool = list(static_data.ALL_PLAYABLE_CHARACTER_IDS)
    owned_chars = {c["UniqueId"] for c in database.get_characters(account_id)}

    # ── 各回の抽選 ───────────────────────────────────────────────
    gacha_results = []
    acquired_map: dict[int, int] = {}  # UniqueId -> gained amount

    # 神名文字 (UniqueId=23) 石
    _STONE_UID = 23
    # ガチャレシート (UniqueId=70184) - 1回につき1個
    _RECEIPT_UID = 70184

    for i in range(pull_count):
        char_id = random.choice(char_pool)

        if char_id in owned_chars:
            # 被り → 神名文字石1個
            stone_item = database.add_or_update_item(account_id, _STONE_UID, 1)
            result = {
                "CharacterId": char_id,
                "Stone": {
                    "Type": 4,
                    "ServerId": stone_item.get("ServerId", 0),
                    "UniqueId": _STONE_UID,
                    "StackCount": 1,
                },
            }
            acquired_map[_STONE_UID] = acquired_map.get(_STONE_UID, 0) + 1
        else:
            # 新キャラ
            cdb = database.add_character(account_id, char_id, star_grade=1)
            result = {
                "CharacterId": char_id,
                "Character": cdb,
            }
            owned_chars.add(char_id)

        gacha_results.append(result)

    # レシート付与
    database.add_or_update_item(account_id, _RECEIPT_UID, pull_count)
    acquired_map[_RECEIPT_UID] = pull_count

    # ── AcquiredItems 構築 (変動アイテムの最終合計) ─────────────────
    acquired_items = []
    for uid, _ in acquired_map.items():
        item = database.add_or_update_item(account_id, uid, 0)
        acquired_items.append({
            "Type": 4,
            "ServerId": item.get("ServerId", 0),
            "UniqueId": uid,
            "StackCount": item.get("StackCount", 0),
        })

    return {
        "PickupFirstGetHistoryDBs": [],
        "UpdateTime": now_iso(),
        "GemBonusRemain": gem_bonus_remain,
        "GachaResults": gacha_results,
        "AcquiredItems": acquired_items,
        "MissionProgressDBs": [],
        "ServerNotification": 8,
    }


def handle_buy_ap(req: dict, account_id: int) -> dict:
    """Protocol 10009 - Shop_BuyAP"""
    purchase_count = req.get("PurchaseCount", 1)
    ap_per_buy = 120
    gem_cost_per_buy = 40  # 通常40ジェム/回

    currency = database.get_currency(account_id)
    currency_dict = dict(currency.get("CurrencyDict", {}))

    current_ap = currency_dict.get("ActionPoint", 0)
    gem_cost = gem_cost_per_buy * purchase_count

    now = now_iso()

    # AP付与 (上限チェックなし — クライアントのExcelDBが表示上限を管理)
    currency_dict["ActionPoint"] = current_ap + ap_per_buy * purchase_count

    # UpdateTimeDict: AP変更時刻を更新 (クライアントの自然回復計算基準点)
    update_time = dict(currency.get("UpdateTimeDict", {}))
    update_time["ActionPoint"] = now
    currency["UpdateTimeDict"] = update_time

    # ジェム消費: GemBonus → GemPaid の順に消費し、Gem は常に合計値に更新
    gem_bonus = currency_dict.get("GemBonus", 0)
    gem_paid = currency_dict.get("GemPaid", 0)
    if gem_bonus >= gem_cost:
        currency_dict["GemBonus"] = gem_bonus - gem_cost
    else:
        remaining = gem_cost - gem_bonus
        currency_dict["GemBonus"] = 0
        currency_dict["GemPaid"] = max(0, gem_paid - remaining)
    # Gem は GemPaid + GemBonus の合計
    currency_dict["Gem"] = currency_dict["GemPaid"] + currency_dict["GemBonus"]
    # Gem関連タイムスタンプも更新
    for key in ("Gem", "GemBonus", "GemPaid"):
        update_time[key] = now

    currency["CurrencyDict"] = currency_dict
    database.update_currency(account_id, currency)

    shop_unique_id = req.get("ShopUniqueId", 21)
    _parcel_entry = {
        "Key": {"Type": 2, "Id": 5},  # ActionPoint
        "Amount": ap_per_buy * purchase_count,
        "Multiplier": {"rawValue": 10000},
        "Probability": {"rawValue": 10000},
    }
    return {
        "AccountCurrencyDB": currency,
        "ConsumeResultDB": {},
        "ParcelResultDB": {
            "AccountCurrencyDB": currency,
            "DisplaySequence": [_parcel_entry],
            "ParcelForMission": [_parcel_entry],
        },
        "ShopProductDB": {
            "ShopExcelId": shop_unique_id,
            "Category": 4,
            "DisplayOrder": 20,
            "PurchaseCount": purchase_count,
            "PurchaseCountLimit": 20,
            "ProductType": 1,
        },
        "MissionProgressDBs": [],
        "ServerNotification": 8,
    }


def _random_char_ids(n: int = 10) -> list:
    """ランダムに n 個のキャラ UniqueId を返す (beforehand gacha 用)"""
    import static_data
    pool = list(static_data.ALL_PLAYABLE_CHARACTER_IDS)
    random.shuffle(pool)
    return pool[:n]


def handle_beforehand_gacha_run(req: dict, account_id: int) -> dict:
    """Protocol 10011 - Shop_BeforehandGachaRun
    プレビューガチャを1セット引いてスナップショットを返す。
    """
    shop_unique_id = req.get("ShopUniqueId", 3)
    goods_id = req.get("GoodsId", 1)

    state = _beforehand_state.setdefault(account_id, {"snapshots": [], "saved_index": None})
    results = _random_char_ids(10)
    state["snapshots"].append(results)
    last_index = len(state["snapshots"]) - 1

    snapshot = {
        "ShopUniqueId": shop_unique_id,
        "GoodsId": goods_id,
        "LastIndex": last_index,
        "LastResults": results,
    }
    # 保存済みスナップショットを付与
    if state["saved_index"] is not None:
        idx = state["saved_index"]
        snapshot["SavedIndex"] = idx
        snapshot["SavedResults"] = state["snapshots"][idx]

    return {
        "Protocol": 10011,
        "SelectGachaSnapshot": snapshot,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def handle_beforehand_gacha_save(req: dict, account_id: int) -> dict:
    """Protocol 10012 - Shop_BeforehandGachaSave
    スナップショットの1つを保存する。
    """
    target_index = req.get("TargetIndex", 0)
    state = _beforehand_state.setdefault(account_id, {"snapshots": [], "saved_index": None})
    state["saved_index"] = target_index

    shop_unique_id = req.get("ShopUniqueId", 3)
    goods_id = req.get("GoodsId", 1)

    saved_results = state["snapshots"][target_index] if target_index < len(state["snapshots"]) else []
    last_results = state["snapshots"][-1] if state["snapshots"] else []

    snapshot = {
        "ShopUniqueId": shop_unique_id,
        "GoodsId": goods_id,
        "LastIndex": len(state["snapshots"]) - 1,
        "LastResults": last_results,
        "SavedIndex": target_index,
        "SavedResults": saved_results,
    }

    return {
        "Protocol": 10012,
        "SelectGachaSnapshot": snapshot,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def handle_beforehand_gacha_pick(req: dict, account_id: int) -> dict:
    """Protocol 10013 - Shop_BeforehandGachaPick
    保存済みスナップショットからキャラを確定取得する。
    """
    shop_unique_id = req.get("ShopUniqueId", 3)
    goods_id = req.get("GoodsId", 1)
    target_index = req.get("TargetIndex", 0)

    state = _beforehand_state.get(account_id, {"snapshots": [], "saved_index": None})
    picked_results = state["snapshots"][target_index] if target_index < len(state["snapshots"]) else _random_char_ids(10)

    # キャラをDBに追加して GachaResults 形式を作る
    gacha_results = []
    acquired_items = []
    owned = {c["UniqueId"] for c in database.get_characters(account_id)}

    for char_id in picked_results:
        if char_id in owned:
            # 被り → 石
            gacha_results.append({
                "CharacterId": char_id,
                "Stone": {
                    "Type": 4,
                    "UniqueId": 23,  # 神名文字
                    "StackCount": 1,
                }
            })
        else:
            cdb = database.add_character(account_id, char_id, star_grade=1)
            gacha_results.append({
                "CharacterId": char_id,
                "Character": cdb,
            })
            owned.add(char_id)

    return {
        "Protocol": 10013,
        "GachaResults": gacha_results,
        "AcquiredItems": acquired_items,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def handle_pickup_selection_get(req: dict, account_id: int) -> dict:
    """Protocol 10014 - Shop_PickupSelectionGachaGet"""
    selection = _pickup_selection.get(account_id, {})
    return {
        "PickupCharacterSelection": selection,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


def handle_pickup_selection_set(req: dict, account_id: int) -> dict:
    """Protocol 10015 - Shop_PickupSelectionGachaSet
    ユーザーが交換したいキャラクターを選択する。
    """
    shop_recruit_id = req.get("ShopRecruitID", 0)
    selection = req.get("PickupCharacterSelection", {})
    acc_sel = _pickup_selection.setdefault(account_id, {})
    acc_sel[str(shop_recruit_id)] = selection
    return {
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


def handle_pickup_selection_buy(req: dict, account_id: int) -> dict:
    """Protocol 10016 - Shop_PickupSelectionGachaBuy
    呼び出しポイント200個を消費してピックアップキャラを1体取得する。
    """
    import static_data

    # 呼び出しポイント 200 消費
    coin_item = database.add_or_update_item(account_id, _RECRUIT_COIN_UID, -_RECRUIT_COIN_EXCHANGE_COST)

    # 選択キャラを取得 (10015 で設定済み)
    shop_recruit_id = req.get("ShopRecruitId", req.get("ShopUniqueId", 0))
    sel = _pickup_selection.get(account_id, {})
    char_id = None
    # selection は {goodsId: charUniqueId} の形式
    for v in sel.get(str(shop_recruit_id), {}).values() if isinstance(sel.get(str(shop_recruit_id)), dict) else []:
        if isinstance(v, int):
            char_id = v
            break
    if char_id is None:
        # フォールバック: ランダムキャラ
        char_id = random.choice(list(static_data.ALL_PLAYABLE_CHARACTER_IDS))

    owned = {c["UniqueId"] for c in database.get_characters(account_id)}

    if char_id in owned:
        stone_item = database.add_or_update_item(account_id, 23, 1)
        gacha_result = {
            "CharacterId": char_id,
            "Stone": {
                "Type": 4,
                "ServerId": stone_item.get("ServerId", 0),
                "UniqueId": 23,
                "StackCount": 1,
            },
        }
    else:
        cdb = database.add_character(account_id, char_id, star_grade=1)
        gacha_result = {"CharacterId": char_id, "Character": cdb}

    acquired_items = [
        {
            "Type": 4,
            "ServerId": coin_item.get("ServerId", 0),
            "UniqueId": _RECRUIT_COIN_UID,
            "StackCount": coin_item.get("StackCount", 0),
        }
    ]

    return {
        "GachaResults": [gacha_result],
        "AcquiredItems": acquired_items,
        "UpdateTime": now_iso(),
        "MissionProgressDBs": [],
        "ServerNotification": 8,
    }


def handle_buy_eligma(req: dict, account_id: int) -> dict:
    """Protocol 10004 - Shop_BuyEligma (カタログショップ)"""
    shop_unique_id   = req.get('ShopUniqueId', 0)
    character_uid    = req.get('CharacterUniqueId', 0)
    purchase_count   = req.get('PurchaseCount', 1)

    item_dbs: dict = {}

    # コスト消費
    # SHOP_COST にない場合 (例: エリグマカタログ ShopExcelId 20000+) は
    # 神名文字 (UniqueId=23) を 1個/回 消費するデフォルトにフォールバック
    cost_info = _get_cost(shop_unique_id) or (4, 23, 1)
    cost_type, cost_id, cost_amount = cost_info
    total_cost = cost_amount * purchase_count
    if cost_type == 4 and total_cost > 0:
        cost_item = database.add_or_update_item(account_id, cost_id, -total_cost)
        csid = str(cost_item.get('ServerId', 0))
        item_dbs[csid] = {
            'Type': 4,
            'ServerId': cost_item.get('ServerId', 0),
            'UniqueId': cost_id,
            'StackCount': cost_item.get('StackCount', 0),
        }

    # 報酬: CharacterUniqueId のエリグマ (アイテムUniqueId = キャラUID) を付与
    reward_item = database.add_or_update_item(account_id, character_uid, purchase_count)
    rsid = str(reward_item.get('ServerId', 0))
    item_dbs[rsid] = {
        'Type': 4,
        'ServerId': reward_item.get('ServerId', 0),
        'UniqueId': character_uid,
        'StackCount': reward_item.get('StackCount', 0),
    }

    # ConsumeResultDB: 変動した全アイテムの残数
    used_items = {sid: v['StackCount'] for sid, v in item_dbs.items() if v.get('ServerId')}

    display_entry = {
        'Key': {'Type': 4, 'Id': character_uid},
        'Amount': purchase_count,
        'Multiplier': {'rawValue': 10000},
        'Probability': {'rawValue': 10000},
    }

    prod = _lookup_product(shop_unique_id)
    prod_db = {
        'ShopExcelId': shop_unique_id,
        'Category': 1,
        'DisplayOrder': prod.get('DisplayOrder', 999),
        'PurchaseCount': purchase_count,
        'PurchaseCountLimit': prod.get('PurchaseCountLimit', 900),
        'ProductType': prod.get('ProductType', 1),
    }

    return {
        'ParcelResultDB': {
            'ItemDBs': item_dbs,
            'DisplaySequence': [display_entry],
            'ParcelForMission': [display_entry],
        },
        'ConsumeResultDB': {
            'UsedItemServerIdAndRemainingCounts': used_items,
        },
        'ShopProductDB': prod_db,
        'ServerTimeTicks': now_ticks(),
        'ServerNotification': 8,
    }


HANDLERS = {
    PROTOCOL_SHOP_LIST:               handle_shop_list,
    PROTOCOL_SHOP_BUY_GACHA3:         handle_buy_gacha3,
    PROTOCOL_SHOP_GACHA_RECRUIT_LIST: handle_gacha_recruit_list,
    PROTOCOL_SHOP_BUY_AP:             handle_buy_ap,
    10000: handle_buy_merchandise,     # Shop_BuyMerchandise
    10001: handle_buy_gacha3,          # Shop_BuyGacha (older version, reuse logic)
    10003: handle_shop_refresh,        # Shop_Refresh (手動リフレッシュ)
    10004: handle_buy_eligma,          # Shop_BuyEligma
    10005: handle_buy_gacha3,          # Shop_BuyGacha2
    10007: handle_buy_merchandise,     # Shop_BuyRefreshMerchandise (同ロジック)
    10010: lambda req, aid: {"AlreadyPicked": False, "BeforehandGachaSnapshot": None, "ServerNotification": 8},  # Shop_BeforehandGachaGet
    10011: handle_beforehand_gacha_run,
    10012: handle_beforehand_gacha_save,
    10013: handle_beforehand_gacha_pick,
    10014: handle_pickup_selection_get,   # Shop_PickupSelectionGachaGet
    10015: handle_pickup_selection_set,   # Shop_PickupSelectionGachaSet
    10016: handle_pickup_selection_buy,   # Shop_PickupSelectionGachaBuy
}
