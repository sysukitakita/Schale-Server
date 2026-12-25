"""
handlers/content.py - ロビー後のコンテンツ系プロトコルハンドラ
"""

import db as database
from models import now_ticks, now_iso


def handle_event_get_image(req):
    return {"Protocol": 10010, "ServerTimeTicks": now_ticks(), "ServerNotification": 8}


def handle_toast_list(req):
    return {"Protocol": 16000, "ToastDBs": [], "ServerTimeTicks": now_ticks(), "ServerNotification": 8}


def handle_conquest_event_rewards(req):
    return {
        "Protocol": 25003,
        "EventRewardIncreaseDBs": [],
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


def handle_content_save_get(req):
    return {"Protocol": 26000, "ServerTimeTicks": now_ticks(), "ServerNotification": 8}


def handle_world_raid_check(req):
    return {
        "Protocol": 15002,
        "ConquestTiles": {},
        "WorldRaidLocalBossDBs": {},
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


def handle_billing_purchase_list(req):
    return {"Protocol": 36001, "Reddots": {}, "ServerTimeTicks": now_ticks(), "ServerNotification": 8}


def handle_clan_check(req):
    return {"Protocol": 28019, "ServerTimeTicks": now_ticks(), "ServerNotification": 8}


def handle_field_raid(req):
    return {"Protocol": 43010, "ServerTimeTicks": now_ticks(), "ServerNotification": 8}


def handle_shop_cash_list(req):
    return {
        "Protocol": 29002,
        "CountList": [],
        "OrderList": [],
        "MonthlyProductList": [],
        "BlockedProductDBs": [],
        "BattlePassProductList": [],
        "PendingProductShopCashIds": [],
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


def handle_scenario_clear(req, account_id: int):
    """Protocol 19001 - Scenario_Clear
    シナリオを初回読了時: GemBonus 40 を付与し ScenarioHistoryDB を保存する。
    """
    scenario_id = req.get("ScenarioId", 0)

    # 既読チェック
    history_list = database.get_scenario_history(account_id)
    already_read = any(h.get("ScenarioUniqueId") == scenario_id for h in history_list)

    currency = database.get_currency(account_id)
    display = []

    if not already_read:
        _GEM_REWARD = 40
        _bp = lambda v: {"rawValue": v}
        cd = currency.setdefault("CurrencyDict", {})
        cd["Gem"]      = cd.get("Gem", 0) + _GEM_REWARD
        cd["GemBonus"] = cd.get("GemBonus", 0) + _GEM_REWARD
        database.update_currency(account_id, currency)
        currency = database.get_currency(account_id)
        display = [
            {"Key": {"Type": 2, "Id": 3}, "Amount": _GEM_REWARD,
             "Multiplier": _bp(10000), "Probability": _bp(10000)},
        ]

    # ScenarioHistoryDB を保存
    history_entry = {"ScenarioUniqueId": scenario_id}
    database.upsert_scenario_history(account_id, scenario_id, history_entry)

    account_db = database.get_account(account_id)

    parcel = {
        "AccountDB": account_db,
        "AccountCurrencyDB": currency,
        "DisplaySequence": display,
        "ParcelForMission": display,
    }

    return {
        "Protocol": 19001,
        "ScenarioHistoryDB": history_entry,
        "ParcelResultDB": parcel,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def handle_scenario_group_history_update(req, account_id: int):
    """Protocol 19002 - Scenario_GroupHistoryUpdate
    シナリオグループ履歴を保存する。
    """
    group_id   = req.get("ScenarioGroupUniqueId", 0)
    scene_type = req.get("ScenarioType", 0)

    history_entry = {
        "ScenarioGroupUniqueId": group_id,
        "ScenarioType":          scene_type,
        "ClearDateTime":         now_iso(),
    }
    database.upsert_scenario_group_history(account_id, group_id, history_entry)

    return {
        "Protocol": 19002,
        "ScenarioGroupHistoryDB": history_entry,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


def handle_scenario_skip(req):
    return {
        "Protocol": 19003,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


def handle_billing_purchase_free(req, account_id: int):
    """Protocol 29003 - Billing_PurchaseFreeProduct
    毎日無料パッケージ: Gold 10000 + GemBonus 10 を付与する。
    """
    ts = now_iso()
    shop_cash_id = req.get("ShopCashId", 0)

    # ── 報酬付与 ───────────────────────────────────────────────────
    # 公式ダンプ (ShopCashId=900000): Type2/Id1 = 10000(Gold), Type2/Id5 = 10(ActionPoint)
    _GOLD_REWARD = 10000
    _AP_REWARD   = 10

    currency = database.get_currency(account_id)
    cd = currency.setdefault("CurrencyDict", {})
    cd["Gold"]        = cd.get("Gold", 0) + _GOLD_REWARD
    cd["ActionPoint"] = cd.get("ActionPoint", 0) + _AP_REWARD
    database.update_currency(account_id, currency)
    currency = database.get_currency(account_id)

    # ── DisplaySequence (報酬表示) ──────────────────────────────────
    _bp = lambda v: {"rawValue": v}
    display = [
        {"Key": {"Type": 2, "Id": 5}, "Amount": _AP_REWARD,
         "Multiplier": _bp(10000), "Probability": _bp(10000)},
        {"Key": {"Type": 2, "Id": 1}, "Amount": _GOLD_REWARD,
         "Multiplier": _bp(10000), "Probability": _bp(10000)},
    ]

    return {
        "Protocol": 29003,
        "ParcelResult": {
            "AccountCurrencyDB": currency,
            "DisplaySequence": display,
            "ParcelForMission": display,
        },
        "MailDB": None,
        "PurchaseProduct": {
            "ShopCashId": shop_cash_id,
            "PurchaseCount": 1,
            "ResetDate": ts,
            "PurchaseDate": ts,
        },
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }
