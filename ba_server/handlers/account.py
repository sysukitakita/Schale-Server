"""
handlers/account.py
アカウント系プロトコルのハンドラ群。

Protocol IDs:
  1000  Account_Create
  1001  Account_Nickname
  1002  Account_Auth
  1004  Account_SetRepresentCharacterAndComment
  1005  Account_GetTutorial
  1006  Account_SetTutorial
  1009  Account_CheckYostar
  1010  Account_CallName
  1011  Account_BirthDay
  1019  Account_LoginSync
"""

import base64
from models import now_ticks, now_iso, make_account_db
import db as database
from datetime import datetime, timezone, timedelta
import session as session_store  # generate_session / validate_session

# --- 定数 ---
PROTOCOL_ACCOUNT_CREATE         = 1000
PROTOCOL_ACCOUNT_NICKNAME       = 1001
PROTOCOL_ACCOUNT_AUTH           = 1002
PROTOCOL_ACCOUNT_SET_REPRESENT  = 1004
PROTOCOL_ACCOUNT_GET_TUTORIAL   = 1005
PROTOCOL_ACCOUNT_SET_TUTORIAL   = 1006
PROTOCOL_ACCOUNT_CHECKYOSTAR    = 1009
PROTOCOL_ACCOUNT_CALLNAME       = 1010
PROTOCOL_ACCOUNT_BIRTHDAY       = 1011
PROTOCOL_ACCOUNT_LOGINSYNC      = 1019


def _base_response() -> dict:
    return {
        "ServerTimeTicks": now_ticks(),
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
        "StaticOpenConditions": _all_open_conditions(),
    }


def _all_open_conditions() -> dict:
    """全コンテンツを開放した状態の OpenConditions を返す (0=開放, 2/32=制限)"""
    return {
        "Shop": 0, "Gacha": 0, "LobbyIllust": 0, "Raid": 0, "Cafe": 0,
        "Unit_Growth_Skill": 0, "Unit_Growth_LevelUp": 0, "Unit_Growth_Transcendence": 0,
        "WeekDungeon": 0, "Arena": 0, "Academy": 0, "Equip": 0, "Item": 0,
        "Mission": 0, "WeekDungeon_Chase": 0,
        "__Deprecated_WeekDungeon_FindGift": 0, "__Deprecated_WeekDungeon_Blood": 0,
        "Story_Sub": 0, "Story_Replay": 0, "None": 0, "Shop_Gem": 0,
        "Craft": 0, "Student": 0, "GuideMission": 0, "Clan": 0, "Echelon": 0,
        "Campaign": 0, "EventContent": 0, "EventStage_1": 0, "EventStage_2": 0,
        "Talk": 0, "Billing": 0, "Schedule": 0, "Story": 0, "Tactic_Speed": 0,
        "Cafe_Invite": 0, "Cafe_Invite_2": 0, "EventMiniGame_1": 2,
        "SchoolDungeon": 0, "TimeAttackDungeon": 0, "ShiftingCraft": 0,
        "Tactic_Skip": 0, "Mulligan": 0, "EventPermanent": 0,
        "Main_L_1_2": 32, "Main_L_1_3": 32, "Main_L_1_4": 32,
        "EliminateRaid": 0, "Cafe_2": 0, "MultiFloorRaid": 0, "StrategySkip": 0,
        "MinigameDreamMaker": 2, "MiniGameDefense": 2, "MiniGameCCG": 0,
        "Main_L_1_5": 32,
    }


# ─────────────────────────────────────────────
def handle_check_yostar(req: dict, account_id: int, aes_key: bytes, aes_iv: bytes) -> dict:
    """
    Protocol 1009 - Account_CheckYostar
    Yostar UID/Token を使ったアカウントチェック。
    """
    yostar_uid = str(req.get("UID", req.get("YostarUID", "")))
    
    # アカウントを DB から検索、なければ作成
    account = database.get_account_by_yostar(yostar_uid)
    if not account:
        account = database.create_account(yostar_uid)
        print(f"[Account] 新規アカウント作成: yostar_uid={yostar_uid}, id={account['ServerId']}")
    
    account_id = account["ServerId"]
    skey = session_store.generate_session(account_id, yostar_uid)
    session_store.link_yostar(yostar_uid, account_id)

    # 50001 で確立した AES キーをそのまま返す (ba_proxy.py L353 参照)
    # これにより以降の通信も同じキーで継続される
    encrypted_key = base64.b64encode(aes_key).decode()
    encrypted_iv  = base64.b64encode(aes_iv).decode()
    signed_key    = encrypted_key
    signed_iv     = encrypted_iv

    try:
        from crypto import rsa_sign
        sig_k = rsa_sign(aes_key)
        sig_i = rsa_sign(aes_iv)
        if sig_k: signed_key = base64.b64encode(sig_k).decode()
        if sig_i: signed_iv  = base64.b64encode(sig_i).decode()
    except Exception:
        pass

    resp = _base_response()
    resp.update({
        "SessionKey": skey,
        "ResultState": 1,
        "ResultMessage": "Success",
        "Birth": "2000-01-01",
        "EncryptedKey": encrypted_key,
        "SignedKey": signed_key,
        "EncryptedIV": encrypted_iv,
        "SignedIV": signed_iv,
    })
    return resp


# dumps/1774067927853_res_proto1002.json から抽出した出席ボーナス定義 (静的)
# 通常ログインボーナス (アロナの出席簿) のみ実装。
# 執念/復帰/初心者ボーナスは別途対応が必要になった時点で追加する。
_ATTENDANCE_BOOK_REWARDS = [
    {
        "UniqueId": 1, "TargetGroup": 1, "Title": "ATTENDANCEBOOK_NORMAL",
        "TitleImagePath": "Uis/01_Common/33_Attendance/ImageFont_Attend_1",
        "BookSize": 10, "StartDate": "2020-11-01T00:00:00",
        "StartableEndDate": "2099-12-31T04:00:00", "EndDate": "2099-12-31T04:00:00",
        "MailType": 1,
        "DailyRewardIcons": {"1":"","2":"","3":"","4":"","5":"","6":"","7":"","8":"","9":"","10":""},
        "DailyRewards": {
            "1":  [{"Key":{"Type":2,"Id":1},   "Amount":20000,"Multiplier":{"rawValue":10000},"Probability":{"rawValue":10000}}],
            "2":  [{"Key":{"Type":4,"Id":11},  "Amount":3,    "Multiplier":{"rawValue":10000},"Probability":{"rawValue":10000}}],
            "3":  [{"Key":{"Type":2,"Id":5},   "Amount":50,   "Multiplier":{"rawValue":10000},"Probability":{"rawValue":10000}}],
            "4":  [{"Key":{"Type":2,"Id":1},   "Amount":20000,"Multiplier":{"rawValue":10000},"Probability":{"rawValue":10000}}],
            "5":  [{"Key":{"Type":2,"Id":3},   "Amount":50,   "Multiplier":{"rawValue":10000},"Probability":{"rawValue":10000}}],
            "6":  [{"Key":{"Type":2,"Id":1},   "Amount":40000,"Multiplier":{"rawValue":10000},"Probability":{"rawValue":10000}}],
            "7":  [{"Key":{"Type":4,"Id":12},  "Amount":1,    "Multiplier":{"rawValue":10000},"Probability":{"rawValue":10000}}],
            "8":  [{"Key":{"Type":2,"Id":5},   "Amount":100,  "Multiplier":{"rawValue":10000},"Probability":{"rawValue":10000}}],
            "9":  [{"Key":{"Type":2,"Id":1},   "Amount":40000,"Multiplier":{"rawValue":10000},"Probability":{"rawValue":10000}}],
            "10": [{"Key":{"Type":2,"Id":3},   "Amount":100,  "Multiplier":{"rawValue":10000},"Probability":{"rawValue":10000}}],
        },
    },
]

# book_unique_id → book 定義の高速検索マップ
_BOOK_MAP = {b["UniqueId"]: b for b in _ATTENDANCE_BOOK_REWARDS}


_JST = timezone(timedelta(hours=9))


def _game_day_start():
    """現在のゲームデイ開始時刻 (04:00 JST 基準) を返す"""
    now = datetime.now(_JST)
    gd = now.replace(hour=4, minute=0, second=0, microsecond=0)
    if now < gd:
        gd -= timedelta(days=1)
    return gd


def _get_available_books(history: list) -> list:
    """今日クレーム可能なログインボーナス帳のリストを返す。

    以下の帳は除外する:
    - 全日クレーム済み (Expired)
    - 今日のゲームデイに既にクレーム済み
    """
    gd = _game_day_start()
    hist_map = {h.get("AttendanceBookUniqueId"): h for h in history}
    result = []
    for book in _ATTENDANCE_BOOK_REWARDS:
        bid = book["UniqueId"]
        book_size = book.get("BookSize", 10)
        attended = hist_map.get(bid, {}).get("AttendedDay", {})
        if len(attended) >= book_size:
            continue  # 全日クレーム済み
        if attended:
            try:
                latest_dt = datetime.fromisoformat(max(attended.values())).replace(tzinfo=_JST)
                if latest_dt >= gd:
                    continue  # 今日既にクレーム済み
            except (ValueError, TypeError):
                pass
        result.append(book)
    return result


def _auto_claim_attendance(account_id: int, history: list):
    """未クレームの出席日を自動的にクレームする (Auth 時に呼ばれる)。
    各 book につき次の 1 日分をクレームする。
    """
    hist_map = {h.get("AttendanceBookUniqueId"): h for h in history}
    now = now_iso()
    for book in _ATTENDANCE_BOOK_REWARDS:
        bid = book["UniqueId"]
        book_size = book.get("BookSize", 10)
        existing = hist_map.get(bid, {})
        attended_day = dict(existing.get("AttendedDay", {}))
        if len(attended_day) >= book_size:
            continue
        # 次の未クレーム日を探す
        next_day = len(attended_day) + 1
        day_key = str(next_day)
        if day_key not in attended_day:
            attended_day[day_key] = now
            database.upsert_attendance_book(account_id, bid, attended_day)


def _format_history(account_id: int, history: list) -> list:
    """AttendanceHistoryDBs に ServerId・Expired を付与して返す。
    _ATTENDANCE_BOOK_REWARDS に存在しない book は除外する。
    normalize_attendance_history で同一ゲームデイのタイムスタンプを分散させる。
    """
    from models import normalize_attendance_history
    normalized = normalize_attendance_history(history)
    result = []
    for entry in normalized:
        bid = entry.get("AttendanceBookUniqueId")
        book = _BOOK_MAP.get(bid)
        if book is None:
            continue  # 未知の book (旧 book9 など) は除外
        attended = entry.get("AttendedDay", {})
        formatted = {
            "ServerId": account_id * 100000 + bid,
            "AttendanceBookUniqueId": bid,
            "AttendedDay": attended,
        }
        if len(attended) >= book.get("BookSize", 10):
            formatted["Expired"] = True
        result.append(formatted)
    return result


def handle_auth(req: dict, account_id: int) -> dict:
    """Protocol 1002 - Account_Auth"""
    account = database.get_account(account_id)
    if not account:
        return {"ErrorCode": 1, "ErrorMessage": "Account not found"}

    account["LastConnectTime"] = now_iso()
    database.update_account(account_id, account)
    new_session = session_store.generate_session(account_id)

    adb = dict(account)
    adb["State"] = 4
    adb.setdefault("Level", 71)
    adb.setdefault("Exp", 0)
    adb.setdefault("RetentionDays", 1)
    adb.setdefault("CreateDate", now_iso())
    adb.setdefault("PublisherAccountId", account_id)
    adb.setdefault("LinkRewardDate", now_iso())
    adb.setdefault("LastReturningDate", now_iso())

    raw_history = _reset_expired_books(account_id, database.get_attendance_history(account_id))

    # 自動クレーム: 未クレームの日があれば Auth 時に自動的にクレームし
    # ポップアップを表示しない (プライベートサーバー仕様)
    available = _get_available_books(raw_history)
    if available:
        _auto_claim_attendance(account_id, raw_history)
        raw_history = database.get_attendance_history(account_id)

    return {
        "Protocol": 1002,
        "CurrentVersion": 415520,
        "BattleValidation": True,
        "TTSCdnUri": "https://prod-voice.bluearchiveyostar.com/prod_new_2/version2/",
        "AccountDB": adb,
        "AttendanceBookRewards": [],
        "AttendanceHistoryDBs": _format_history(account_id, raw_history),
        "RepurchasableMonthlyProductCountDBs": [],
        "MonthlyProductParcel": [],
        "MonthlyProductMail": [],
        "BiweeklyProductParcel": [],
        "BiweeklyProductMail": [],
        "WeeklyProductParcel": [],
        "WeeklyProductMail": [],
        "EncryptedUID": "",
        "AccountRestrictionsDB": {},
        "IssueAlertInfos": [],
        "OptionDB": {},
        "AccountLimitedFlashSaleDBs": [],
        "NewlyAddedShopCashIds": [],
        "StaticOpenConditions": _all_open_conditions(),
        "SessionKey": new_session,
        "AccountId": account_id,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def handle_create(req: dict, account_id: int) -> dict:
    """Protocol 1000 - Account_Create"""
    return _base_response()


def handle_nickname(req: dict, account_id: int) -> dict:
    """Protocol 1001 - Account_Nickname"""
    account = database.get_account(account_id)
    if account:
        nickname = req.get("Nickname", "Sensei")
        account["Nickname"] = nickname
        account["CallName"] = nickname
        database.update_account(account_id, account)
    resp = _base_response()
    resp["AccountDB"] = account
    return resp


def handle_callname(req: dict, account_id: int) -> dict:
    """Protocol 1010 - Account_CallName"""
    account = database.get_account(account_id)
    if account:
        account["CallName"] = req.get("CallName", account.get("CallName", "Sensei"))
        database.update_account(account_id, account)
    resp = _base_response()
    resp["AccountDB"] = account
    return resp


def handle_birthday(req: dict, account_id: int) -> dict:
    """Protocol 1011 - Account_BirthDay"""
    account = database.get_account(account_id)
    resp = _base_response()
    resp["AccountDB"] = account
    return resp


def handle_set_represent(req: dict, account_id: int) -> dict:
    """Protocol 1004 - Account_SetRepresentCharacterAndComment"""
    account = database.get_account(account_id)
    if account:
        account["RepresentCharacterServerId"] = req.get("RepresentCharacterServerId", 0)
        account["Comment"] = req.get("Comment", "")
        database.update_account(account_id, account)
    resp = _base_response()
    resp["AccountDB"] = account
    return resp


def handle_get_tutorial(req: dict, account_id: int) -> dict:
    """Protocol 1005 - Account_GetTutorial"""
    ids = database.get_tutorials(account_id)
    resp = _base_response()
    resp["TutorialIds"] = ids
    return resp


def handle_set_tutorial(req: dict, account_id: int) -> dict:
    """Protocol 1006 - Account_SetTutorial"""
    ids = req.get("TutorialIds", [])
    database.set_tutorials(account_id, list(ids))
    return _base_response()


def _reset_expired_books(account_id: int, history: list) -> list:
    """全日クレーム済み (Expired) / BookSize超過の出席帳を DB からリセットし、
    更新後の履歴を返す。リセット後は次サイクルの Day 1 から始められる。

    ※ 最終クレームが今日のゲームデイに含まれる場合はリセットしない。
    (翌日以降のログインで初めてリセットされ、新サイクルが開始する)
    """
    gd = _game_day_start()
    updated = []
    for entry in history:
        bid = entry.get("AttendanceBookUniqueId")
        book = _BOOK_MAP.get(bid)
        if book is None:
            continue
        attended = entry.get("AttendedDay", {})
        book_size = book.get("BookSize", 10)
        if len(attended) >= book_size:
            # 最終クレームが今日のゲームデイなら翌日までリセットしない
            try:
                latest = max(attended.values())
                latest_dt = datetime.fromisoformat(latest).replace(tzinfo=_JST)
                if latest_dt >= gd:
                    # 今日完了 → Expired として保持 (ポップアップは出ない)
                    updated.append(entry)
                    continue
            except (ValueError, TypeError):
                pass
            # 前日以前に完了 → リセットして新サイクル
            database.delete_attendance_history(account_id, bid)
        else:
            # BookSize を超えるキーがあれば除去
            if any(int(k) > book_size for k in attended if k.isdigit()):
                trimmed = {k: v for k, v in attended.items() if k.isdigit() and int(k) <= book_size}
                entry["AttendedDay"] = trimmed
                if len(trimmed) >= book_size:
                    database.delete_attendance_history(account_id, bid)
                    continue
            updated.append(entry)
    return updated


def handle_login_sync(req: dict, account_id: int) -> dict:
    """
    Protocol 1017/1019 - Account_LoginSync
    ダンプに依存せず、DB の状態から完全に動的に構築する。
    """
    import random
    from handlers.cafe import _build_cafe_db

    currency         = database.get_currency(account_id)
    chars            = database.get_characters(account_id)
    echelons         = database.get_echelons(account_id)
    cafes            = database.get_cafes(account_id)

    # その日初回アクセス: 訪問生徒を更新して IsNew=True にする
    today = datetime.now().date()
    for cafe in cafes:
        last_summon = cafe.get("LastSummonDate", "0001-01-01T00:00:00")
        try:
            last_date = datetime.fromisoformat(last_summon[:10]).date()
        except Exception:
            last_date = None
        if last_date != today:
            if chars:
                selected = random.sample(chars, min(5, len(chars)))
                cafe["CafeVisitCharacterDBs"] = {
                    str(ch["UniqueId"]): {"UniqueId": ch["UniqueId"]}
                    for ch in selected
                }
            cafe["IsNew"] = True
            cafe["LastSummonDate"] = now_iso()
            database.update_cafe(cafe.get("CafeDBId", 1), cafe)

    equipment        = database.get_equipment(account_id)
    stage_history    = database.get_stage_history(account_id)
    ch_rewards       = database.get_chapter_clear_rewards(account_id)
    scenarios        = database.get_scenario_history(account_id)
    scenario_groups  = database.get_scenario_group_history(account_id)
    mt_outlines      = database.get_momotalk_outlines(account_id)

    # ダンプに合わせてエシェロンタイプを補完 (1-14, 17, 19-22)
    from models import make_echelon_db
    existing_types = {(e.get("EchelonType"), e.get("EchelonNumber", 1)) for e in echelons}
    for etype in [1,2,3,4,5,6,7,8,9,10,11,12,13,14,17,19,20,21,22]:
        if (etype, 1) not in existing_types:
            echelons.append(make_echelon_db(account_id, echelon_type=etype))

    return {
        "Protocol": 1017,
        "ServerTimeTicks": now_ticks(),
        "FriendCode": f"{account_id:016d}",
        "PickupFirstGetHistoryDBs": [],
        "AccountLevelRewardIds": [],
        "ServerNotification": 8,
        "StaticOpenConditions": _all_open_conditions(),

        # ── 通貨 ──────────────────────────────────────────────────────
        "AccountCurrencySyncResponse": {
            "Protocol": 1003,
            "AccountCurrencyDB": currency,
            "ExpiredCurrency": {},
        },

        # ── キャラクター ──────────────────────────────────────────────
        "CharacterListResponse": {
            "Protocol": 2000,
            "CharacterDBs": chars,
            "TSSCharacterDBs": [],
            "WeaponDBs": database.get_weapons(account_id),
            "CostumeDBs": [],
        },

        # ── 装備 ──────────────────────────────────────────────────────
        "EquipmentItemListResponse": {
            "Protocol": 3000,
            "EquipmentDBs": equipment,
        },

        # ── ギア ──────────────────────────────────────────────────────
        "CharacterGearListResponse": {
            "Protocol": 44000,
            "GearDBs": [],
        },

        # ── 部隊編成 ──────────────────────────────────────────────────
        "EchelonListResponse": {
            "Protocol": 5000,
            "EchelonDBs": echelons,
        },

        # ── メモリーロビー ─────────────────────────────────────────────
        "MemoryLobbyListResponse": {
            "Protocol": 12000,
            "MemoryLobbyDBs": database.get_memory_lobbies(account_id),
        },

        # ── キャンペーン ──────────────────────────────────────────────
        "CampaignListResponse": {
            "Protocol": 6000,
            "StageHistoryDBs": stage_history,
            "CampaignChapterClearRewardHistoryDBs": ch_rewards,
            "StrategyObjecthistoryDBs": [],
            "EventContentCarryoverStageSaveDBs": [],
        },

        # ── シナリオ履歴 ──────────────────────────────────────────────
        "ScenarioListResponse": {
            "Protocol": 19000,
            "ScenarioHistoryDBs": scenarios,
            "ScenarioGroupHistoryDBs": scenario_groups,
        },

        # ── MomoTalk ─────────────────────────────────────────────────
        "MomotalkOutlineResponse": {
            "Protocol": 33000,
            "MomoTalkOutLineDBs": mt_outlines,   # キー名は大文字L (ダンプ準拠)
            "FavorScheduleRecords": {},           # Dict<long, List<long>> — 配列[]はNG
        },

        # ── カフェ ──────────────────────────────────────────────────────
        "CafeGetInfoResponse": {
            "Protocol": 20000,
            "CafeDBs": [_build_cafe_db(account_id, c) for c in cafes],
            "CafeDB": next((_build_cafe_db(account_id, c) for c in cafes if c.get("CafeId") == 1), _build_cafe_db(account_id, cafes[0]) if cafes else {}),
            "FurnitureDBs": database.get_furniture(account_id),
        },

        # ── アリーナ ──────────────────────────────────────────────────
        "ArenaLoginResponse": {
            "Protocol": 22001,
            "ArenaPlayerInfoDB": database.get_arena(account_id),
        },

        # ── 静的/共通サブレスポンス ────────────────────────────────────
        "RaidLoginResponse": {
            "Protocol": 17018,
            "SeasonType": 0,  # RaidSeasonType.None — LoginSync時はNone
            "ServerNotification": 8,
        },
        "EliminateRaidLoginResponse": {
            "Protocol": 45000,
            "SeasonType": 0,  # RaidSeasonType.None — LoginSync時はNone、Lobby時にOpenを返す
            "CanReceiveRankingReward": False,
            "ReceiveLimitedRewardIds": [],
            "SweepPointByRaidUniqueId": {},
            "LastSettledRanking": 0,
            "LastSettledTier": 0,
            "ServerNotification": 8,
        },
        "CraftInfoListResponse": {
            "Protocol": 21000,
        },
        "ClanLoginResponse": {
            "Protocol": 28001,
            "AccountClanMemberDB": {"AccountId": account_id},
        },
        "ShopGachaRecruitListResponse": {
            "Protocol": 10006,
            "ShopFreeRecruitHistoryDBs": [],
        },
        "TimeAttackDungeonLoginResponse": {
            "Protocol": 39006,
        },
        "BillingPurchaseListByYostarResponse": {
            "Protocol": 29002,
            "CountList": [],
            "OrderList": [],
            "MonthlyProductList": [],
            "BlockedProductDBs": [],
            "BattlePassProductList": [],
            "PendingProductShopCashIds": [],
        },
        "EventContentPermanentListResponse": {
            "Protocol": 30041,
            "PermanentDBs": [
                {"EventContentId": eid} for eid in [
                    900801,900802,900803,900804,900805,900806,900808,900809,900810,
                    900812,900813,900814,900816,900817,900818,900819,900820,900825,
                    900826,900827,900828,900829,900830,900832,900701,900815,
                ]
            ],
        },
        "AttachmentGetResponse": {
            "Protocol": 46000,
        },
        "AttachmentEmblemListResponse": {
            "Protocol": 46001,
            "EmblemDBs": [
                {"Type": 20, "UniqueId": i, "ReceiveDate": "2026-01-01T00:00:00"}
                for i in range(1, 6)
            ],
        },
        "ContentSweepMultiSweepPresetListResponse": {
            "Protocol": 27002,
            "MultiSweepPresetDBs": [],
        },
        "StickerListResponse": {
            "Protocol": 47000,
            "StickerBookDB": {
                "AccountId": account_id,
                "UnusedStickerDBs": [],
                "UsedStickerDBs": [],
            },
        },
        "MultiFloorRaidSyncResponse": {
            "Protocol": 49000,
            "MultiFloorRaidDBs": [{"SeasonId": 25, "ClearBattleFrame": -1}],
        },
        "MultiFloorRaidLoginResponse": {
            "Protocol": 49004,
        },
    }


HANDLERS = {
    PROTOCOL_ACCOUNT_CREATE:        handle_create,
    PROTOCOL_ACCOUNT_NICKNAME:      handle_nickname,
    PROTOCOL_ACCOUNT_AUTH:          handle_auth,
    PROTOCOL_ACCOUNT_SET_REPRESENT: handle_set_represent,
    PROTOCOL_ACCOUNT_GET_TUTORIAL:  handle_get_tutorial,
    PROTOCOL_ACCOUNT_SET_TUTORIAL:  handle_set_tutorial,
    # 1009 は dispatch で直接 handle_check_yostar(req, 0, aes_key, aes_iv) を呼ぶため除外
    PROTOCOL_ACCOUNT_CALLNAME:      handle_callname,
    PROTOCOL_ACCOUNT_BIRTHDAY:      handle_birthday,
    PROTOCOL_ACCOUNT_LOGINSYNC:     handle_login_sync,
    1012: handle_auth,  # Account_Auth2 (same as Auth)
    1013: lambda req, aid: {"ServerTimeTicks": now_ticks(), "ServerNotification": 12},  # Account_LinkReward
    1003: lambda req, aid: {  # Account_CurrencySync
        "Protocol": 1003,
        "AccountCurrencyDB": database.get_currency(aid),
        "ExpiredCurrency": {},
        "ServerTimeTicks": now_ticks(),
    },
}
