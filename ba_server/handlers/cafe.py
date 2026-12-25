"""
handlers/cafe.py - カフェプロトコルのハンドラ群
handlers/mail.py - メールプロトコルのハンドラ群
handlers/character.py - キャラクター強化プロトコルのハンドラ群
handlers/mission.py - ミッションプロトコルのハンドラ群
handlers/campaign.py - キャンペーンプロトコルのハンドラ群
handlers/raid.py - 総力戦プロトコルのハンドラ群

(このファイルはcafe.pyとして保存)
"""

from models import now_ticks, now_iso
import db as database

# Cafe Protocol IDs
PROTOCOL_CAFE_GET       = 20000
PROTOCOL_CAFE_ACK       = 20001
PROTOCOL_CAFE_DEPLOY    = 20002
PROTOCOL_CAFE_RELOCATE  = 20003
PROTOCOL_CAFE_REMOVE    = 20004
PROTOCOL_CAFE_REMOVE_ALL = 20005
PROTOCOL_CAFE_INTERACT  = 20006
PROTOCOL_CAFE_SUMMON    = 20015
PROTOCOL_CAFE_RECV_CURRENCY = 20013


def _resp_base():
    return {
        "ServerTimeTicks": now_ticks(),
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def _normalize_cafe_db(cafe: dict) -> dict:
    """
    CafeDBを公式サーバー形式に正規化する。
    CafeRank=10 / ProductionAppliedTime はDB保存値を維持 (収入タイマー保護)
    """
    cafe.setdefault("LastSummonDate", "0001-01-01T00:00:00")
    cafe.setdefault("IsNew", False)

    # CafeRank は必ず 10 にする
    cafe["CafeRank"] = 10

    # CafeId=1: ActionPoint(Id=5) + Gold(Id=1) / CafeId=2: Gold(Id=1) のみ
    cafe_id = cafe.get("CafeId", 1)

    # ProductionAppliedTime は DB の保存値を使う (収入計算の基準時刻)
    # now() で上書きすると「経過時間=0 → 収入=0」になるバグが発生する
    applied_time = cafe.get("ProductionAppliedTime") or "2024-01-01T00:00:00"
    # 公式: CafeId=1 comfort=3000, CafeId=2 comfort=220 (rank1+基本家具)
    comfort = 3000 if cafe_id == 1 else 220

    # ProductionParcelInfos は公式フォーマットに合わせて Amount なし (Key のみ)
    # 公式サーバーは Amount を含めない; クライアントが AppliedDate+ComfortValue から自前計算する
    if cafe_id == 2:
        parcels = [{"Key": {"Type": 2, "Id": 1}}]
    else:
        parcels = [
            {"Key": {"Type": 2, "Id": 1}},
            {"Key": {"Type": 2, "Id": 5}},
        ]

    cafe["ProductionDB"] = {
        "CafeDBId": cafe.get("CafeDBId", 1),
        "ComfortValue": comfort,
        "AppliedDate": applied_time,
        "ProductionParcelInfos": parcels,
    }
    # ProductionAppliedTime はそのまま保持 (上書きしない)
    cafe.setdefault("ProductionAppliedTime", "2024-01-01T00:00:00")
    # visitor フォーマット正規化: 公式形式に合わせる
    # 通常訪問 → {"UniqueId": N} / チケット召喚済み → {"UniqueId": N, "ServerId": M}
    raw_visitors = cafe.get("CafeVisitCharacterDBs", {})
    if raw_visitors:
        normalized = {}
        for k, v in raw_visitors.items():
            if isinstance(v, dict) and v.get("UniqueId"):
                uid = v["UniqueId"]
                sid = v.get("ServerId", 0)
                if sid:
                    normalized[str(uid)] = {"UniqueId": uid, "ServerId": sid}
                else:
                    normalized[str(uid)] = {"UniqueId": uid}
        cafe["CafeVisitCharacterDBs"] = normalized
    else:
        cafe["CafeVisitCharacterDBs"] = {}
    return cafe


def _build_cafe_db(account_id: int, cafe: dict) -> dict:
    """furniture DB から家具を取得して CafeDB に設定してから正規化する。
    furniture テーブルが空の場合はデフォルト家具を lazy seed する。
    CafeVisitCharacterDBs が空の場合はランダムキャラで自動補充して DB に保存する。
    """
    import random
    cafe_id = cafe.get("CafeId", 1)
    cafe_db_id = cafe.get("CafeDBId", 1)

    # ── 家具 ──────────────────────────────────────────────────────────
    furniture = database.get_furniture_by_cafe_id(account_id, cafe_id)
    if not furniture:
        furniture = database.seed_default_furniture(account_id, cafe_id, cafe_db_id)
    cafe["FurnitureDBs"] = furniture

    # ── 訪問生徒の自動補充 ────────────────────────────────────────────
    # 保存済みの visitors が空の場合のみ補充する
    # (format は公式に合わせ: key=UniqueId文字列, value={"UniqueId": N})
    if not cafe.get("CafeVisitCharacterDBs"):
        chars = database.get_characters(account_id)
        if chars:
            selected = random.sample(chars, min(5, len(chars)))
            visit_chars = {
                str(ch["UniqueId"]): {"UniqueId": ch["UniqueId"]}
                for ch in selected
            }
            cafe["CafeVisitCharacterDBs"] = visit_chars
            database.update_cafe(cafe_db_id, cafe)

    return _normalize_cafe_db(cafe)


def handle_cafe_get(req: dict, account_id: int) -> dict:
    """Protocol 20000 - Cafe_Get: カフェ情報一覧取得"""
    import random
    from datetime import datetime
    cafes = database.get_cafes(account_id)
    today = datetime.now().date()

    for cafe in cafes:
        last_summon = cafe.get("LastSummonDate", "0001-01-01T00:00:00")
        try:
            last_date = datetime.fromisoformat(last_summon[:10]).date()
        except Exception:
            last_date = None

        if last_date != today:
            # その日初回アクセス: 訪問生徒を更新
            chars = database.get_characters(account_id)
            if chars:
                selected = random.sample(chars, min(5, len(chars)))
                cafe["CafeVisitCharacterDBs"] = {
                    str(ch["UniqueId"]): {"UniqueId": ch["UniqueId"]}
                    for ch in selected
                }
            cafe["IsNew"] = True
            cafe["LastSummonDate"] = now_iso()
            database.update_cafe(cafe.get("CafeDBId", 1), cafe)
        else:
            # 同日の再アクセス: IsNew=False にして訪問リスト表示を抑制
            if cafe.get("IsNew"):
                cafe["IsNew"] = False
                database.update_cafe(cafe.get("CafeDBId", 1), cafe)

    built = [_build_cafe_db(account_id, c) for c in cafes]
    primary = next((c for c in built if c.get("CafeId") == 1), built[0] if built else {})
    r = _resp_base()
    r["CafeDBs"] = built
    r["CafeDB"] = primary
    # 上位の FurnitureDBs は全カフェの配置済み家具を合算 (公式形式)
    r["FurnitureDBs"] = database.get_furniture(account_id)
    return r


def handle_cafe_ack(req: dict, account_id: int) -> dict:
    """Protocol 20001 - Cafe_Ack: 資源の回収 (収入回収後に ProductionAppliedTime をリセット)"""
    cafes = database.get_cafes(account_id)
    target = next((c for c in cafes if c.get("CafeDBId") == req.get("CafeDBId")), cafes[0] if cafes else {})
    if target:
        target["ProductionAppliedTime"] = now_iso()
        database.update_cafe(target.get("CafeDBId", 1), target)
    r = _resp_base()
    r["CafeDB"] = _build_cafe_db(account_id, target) if target else {}
    return r


def handle_cafe_deploy(req: dict, account_id: int) -> dict:
    """Protocol 20002 - Cafe_Deploy: 家具の配置"""
    cafes = database.get_cafes(account_id)
    r = _resp_base()
    r["CafeDB"] = _build_cafe_db(account_id, cafes[0]) if cafes else {}
    r["NewFurnitureServerId"] = 0
    r["ChangedFurnitureDBs"] = []
    return r


def handle_cafe_interact(req: dict, account_id: int) -> dict:
    """Protocol 20006 - Cafe_Interact"""
    cafes = database.get_cafes(account_id)
    char_unique_id = req.get("CharacterId")
    character_db = database.get_character_by_unique_id(account_id, char_unique_id) if char_unique_id else None
    r = _resp_base()
    r["CafeDB"] = _build_cafe_db(account_id, cafes[0]) if cafes else {}
    r["CharacterDB"] = character_db
    return r


def handle_cafe_recv_currency(req: dict, account_id: int) -> dict:
    """Protocol 20013 - Cafe_ReceiveCurrency: AP/クレジット回収"""
    from datetime import datetime as _dt

    # 経過時間から蓄積収入を計算 (公式: ComfortValue * 1.531 Gold/h, * 0.001806 AP/h, 24h上限)
    cafes = database.get_cafes(account_id)
    total_gold = 0
    total_ap = 0
    now = now_iso()
    for cafe in cafes:
        comfort = 3000 if cafe.get("CafeId") == 1 else 220
        applied = cafe.get("ProductionAppliedTime") or "2024-01-01T00:00:00"
        try:
            elapsed = max(0.0, (_dt.now() - _dt.fromisoformat(applied[:19])).total_seconds())
            hours = min(elapsed / 3600.0, 24.0)
        except Exception:
            hours = 0.0
        total_gold += int(hours * comfort * 1.531)
        if cafe.get("CafeId") == 1:
            total_ap += int(hours * comfort * 0.001806)
        cafe["ProductionAppliedTime"] = now
        database.update_cafe(cafe.get("CafeDBId", 1), cafe)

    total_gold = max(total_gold, 1)
    total_ap   = max(total_ap, 1)

    # AP/Gold を通貨に加算
    currency = database.get_currency(account_id)
    c_dict = currency.get("CurrencyDict", {})
    c_dict["ActionPoint"] = min(c_dict.get("ActionPoint", 0) + total_ap, 999)
    c_dict["Gold"] = c_dict.get("Gold", 0) + total_gold
    currency["CurrencyDict"] = c_dict
    database.update_currency(account_id, currency)

    built_cafes = [_build_cafe_db(account_id, c) for c in cafes]
    primary_built = next((c for c in built_cafes if c.get("CafeId") == 1), built_cafes[0] if built_cafes else {})

    r = _resp_base()
    r["CafeDB"] = primary_built
    r["CafeDBs"] = built_cafes
    r["ParcelResultDB"] = {
        "AccountCurrencyDB": currency,
        "DisplaySequence": [
            {"Key": {"Type": 2, "Id": 1}, "Amount": total_gold,
             "Multiplier": {"rawValue": 10000}, "Probability": {"rawValue": 10000}},
            {"Key": {"Type": 2, "Id": 5}, "Amount": total_ap,
             "Multiplier": {"rawValue": 10000}, "Probability": {"rawValue": 10000}},
        ],
        "ParcelForMission": [
            {"Key": {"Type": 2, "Id": 1}, "Amount": total_gold,
             "Multiplier": {"rawValue": 10000}, "Probability": {"rawValue": 10000}},
            {"Key": {"Type": 2, "Id": 5}, "Amount": total_ap,
             "Multiplier": {"rawValue": 10000}, "Probability": {"rawValue": 10000}},
        ],
    }
    return r


def handle_cafe_summon(req: dict, account_id: int) -> dict:
    """Protocol 20015 - Cafe_Summon: ランダム生徒をカフェに招待"""
    import random
    cafes = database.get_cafes(account_id)
    cafe_db_id = req.get("CafeDBId", 1)
    target = next((c for c in cafes if c.get("CafeDBId") == cafe_db_id), cafes[0] if cafes else {})

    chars = database.get_characters(account_id)
    if chars:
        # 既存 visitors を保持しつつ1体を新規召喚として追加
        # 公式フォーマット: 通常 → {"UniqueId": N}, 新規召喚 → {"IsSummon": true, "UniqueId": N, "ServerId": S}
        existing = target.get("CafeVisitCharacterDBs", {})
        # UniqueId key の形式に正規化
        cleaned = {}
        for v in existing.values():
            uid = v.get("UniqueId", 0)
            if uid:
                sid = v.get("ServerId", 0)
                if sid:
                    cleaned[str(uid)] = {"UniqueId": uid, "ServerId": sid}
                else:
                    cleaned[str(uid)] = {"UniqueId": uid}

        new_char = random.choice(chars)
        new_uid = new_char.get("UniqueId", 0)
        new_sid = new_char.get("ServerId", 0)
        if new_sid:
            cleaned[str(new_uid)] = {"UniqueId": new_uid, "ServerId": new_sid}
        else:
            cleaned[str(new_uid)] = {"UniqueId": new_uid}

        # 最大5体に制限 (古いものから削除)
        if len(cleaned) > 5:
            keys = list(cleaned.keys())
            cleaned = {k: cleaned[k] for k in keys[-5:]}

        target["CafeVisitCharacterDBs"] = cleaned
        target["IsNew"] = True
    else:
        target["CafeVisitCharacterDBs"] = {}
        target["IsNew"] = False

    target["LastSummonDate"] = now_iso()
    database.update_cafe(target.get("CafeDBId", 1), target)

    # 全カフェを取得して CafeDBs を構築
    all_cafes = database.get_cafes(account_id)
    built_cafes = [_build_cafe_db(account_id, c) for c in all_cafes]
    target_built = next((c for c in built_cafes if c.get("CafeDBId") == cafe_db_id), built_cafes[0] if built_cafes else {})

    r = _resp_base()
    r["CafeDB"] = target_built
    r["CafeDBs"] = built_cafes
    return r


def handle_cafe_open(req: dict, account_id: int) -> dict:
    """Protocol 20018 - Cafe_Open: カフェへの入場"""
    cafe_id = req.get("CafeId", 1)
    cafes = database.get_cafes(account_id)
    target = next((c for c in cafes if c.get("CafeId") == cafe_id), cafes[0] if cafes else {})
    built = _build_cafe_db(account_id, target) if target else {}
    r = _resp_base()
    r["OpenedCafeDB"] = built
    # CafeDB も返す (クライアントが快適度/利益の初期表示に使用)
    r["CafeDB"] = built
    # FurnitureDBs は開いたカフェの配置済み家具
    r["FurnitureDBs"] = built.get("FurnitureDBs", [])
    return r


HANDLERS = {
    PROTOCOL_CAFE_GET:          handle_cafe_get,
    PROTOCOL_CAFE_ACK:          handle_cafe_ack,
    PROTOCOL_CAFE_DEPLOY:       handle_cafe_deploy,
    PROTOCOL_CAFE_RELOCATE:     lambda req, aid: {**_resp_base(), "CafeDB": {}, "RelocatedFurnitureDB": None},
    PROTOCOL_CAFE_REMOVE:       lambda req, aid: {**_resp_base(), "CafeDB": {}, "FurnitureDBs": []},
    PROTOCOL_CAFE_REMOVE_ALL:   lambda req, aid: {**_resp_base(), "CafeDB": {}, "FurnitureDBs": []},
    PROTOCOL_CAFE_INTERACT:     handle_cafe_interact,
    PROTOCOL_CAFE_SUMMON:       handle_cafe_summon,
    PROTOCOL_CAFE_RECV_CURRENCY: handle_cafe_recv_currency,
    20007: lambda req, aid: {**_resp_base(), "PresetDBs": []},    # Cafe_ListPreset
    20008: lambda req, aid: _resp_base(),                          # Cafe_RenamePreset
    20009: lambda req, aid: _resp_base(),                          # Cafe_ClearPreset
    20010: lambda req, aid: _resp_base(),                          # Cafe_UpdatePresetFurniture
    20011: lambda req, aid: _resp_base(),                          # Cafe_ApplyPreset
    20012: lambda req, aid: _resp_base(),                          # Cafe_RankUp
    20014: lambda req, aid: _resp_base(),                          # Cafe_GiveGift
    20016: lambda req, aid: {**_resp_base(), "TrophyHistoryDBs": []},  # Cafe_TrophyHistory
    20017: lambda req, aid: {**_resp_base(), "CafeDBs": [], "FurnitureDBs": []},  # Cafe_ApplyTemplate
    20018: handle_cafe_open,                                       # Cafe_Open
    20019: lambda req, aid: {**_resp_base(), "CafeDB": {}},       # Cafe_Travel
    20020: lambda req, aid: {**_resp_base(), "CafeDB": {}},       # Cafe_SummonCharacterTicketUse
    20021: lambda req, aid: {**_resp_base(), "PresetDB": None},   # Cafe_PresetDetail
    20022: lambda req, aid: _resp_base(),                          # Cafe_UpdateCopyPresetFurniture
}
