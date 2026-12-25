"""
handlers/common.py
軽量プロトコルのハンドラ群。
NetworkTime, OpenCondition, ProofToken, Toast, Session, Queuing など。
"""

from models import now_ticks, now_iso
import db as database

# Protocol IDs
PROTOCOL_NETWORKTIME_SYNC       = 3
PROTOCOL_OPENCONDITION_LIST     = 15000
PROTOCOL_OPENCONDITION_SET      = 15001
PROTOCOL_TOAST_LIST             = 16000
PROTOCOL_SESSION_INFO           = 2


def handle_network_time(req: dict, account_id: int) -> dict:
    """クライアントのクロック同期に応じる"""
    return {
        "ServerTimeTicks": now_ticks(),
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


_STATIC_OPEN_CONDITIONS = {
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


def handle_open_condition_list(req: dict, account_id: int) -> dict:
    """すべてのコンテンツ開放条件を「開放済み」として返す"""
    return {
        "StaticOpenConditions": _STATIC_OPEN_CONDITIONS,
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def handle_open_condition_set(req: dict, account_id: int) -> dict:
    return {}


def handle_toast_list(req: dict, account_id: int) -> dict:
    return {"ToastDBs": []}


def handle_session_info(req: dict, account_id: int) -> dict:
    return {}


def _handle_scenario_list(req: dict, account_id: int) -> dict:
    """Protocol 19000 - Scenario_List: DB からシナリオ履歴を返す"""
    return {
        "Protocol": 19000,
        "ScenarioHistoryDBs": database.get_scenario_history(account_id),
        "ScenarioGroupHistoryDBs": database.get_scenario_group_history(account_id),
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def _handle_scenario_clear(req: dict, account_id: int) -> dict:
    """Protocol 19001 - Scenario_Clear: クリア状態を DB に保存し初回に石を付与"""
    scenario_id = req.get("ScenarioId", req.get("ScenarioUniqueId", 0))

    history_list = database.get_scenario_history(account_id)
    already_read = any(h.get("ScenarioUniqueId") == scenario_id for h in history_list)

    currency = database.get_currency(account_id)
    display = []

    if not already_read:
        _GEM = 40
        cd = currency.setdefault("CurrencyDict", {})
        cd["Gem"]      = cd.get("Gem", 0) + _GEM
        cd["GemBonus"] = cd.get("GemBonus", 0) + _GEM
        database.update_currency(account_id, currency)
        currency = database.get_currency(account_id)
        display = [{"Key": {"Type": 2, "Id": 3}, "Amount": _GEM,
                    "Multiplier": {"rawValue": 10000}, "Probability": {"rawValue": 10000}}]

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


def _handle_scenario_group_history_update(req: dict, account_id: int) -> dict:
    """Protocol 19002 - Scenario_GroupHistoryUpdate: グループ進行を DB に保存"""
    group_id = req.get("ScenarioGroupUniqueId", 0)
    data = {
        "ScenarioGroupUniqueId": group_id,
        "ScenarioType": req.get("ScenarioType", 1),
        "ClearDateTime": now_iso(),
    }
    if group_id:
        database.upsert_scenario_group_history(account_id, group_id, data)
    return {
        "Protocol": 19002,
        "ScenarioGroupHistoryDB": data,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def _handle_attendance_list(req: dict, account_id: int) -> dict:
    """Protocol 9000 - Attendance_List: 出席ボーナス一覧"""
    from models import now_ticks
    from handlers.account import _format_history, _auto_claim_attendance, _ATTENDANCE_BOOK_REWARDS
    raw_history = database.get_attendance_history(account_id)
    # 自動クレーム (ポップアップ抑止)
    _auto_claim_attendance(account_id, raw_history)
    raw_history = database.get_attendance_history(account_id)
    return {
        "AttendanceBookRewards": [],
        "AttendanceHistoryDBs": _format_history(account_id, raw_history),
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


def _handle_attendance_reward(req: dict, account_id: int) -> dict:
    """Protocol 9001 - Attendance_Reward: 出席ボーナス受取 + 履歴保存"""
    from models import now_iso
    book_unique_id = req.get("AttendanceBookUniqueId", 1)
    step = req.get("Step", 1)
    day_key = str(step)  # 9001 の Step は 1-indexed
    now = now_iso()

    # 既存の AttendedDay を読み込んで追加
    all_history = database.get_attendance_history(account_id)
    hist_map = {h.get("AttendanceBookUniqueId"): h for h in all_history}
    existing = hist_map.get(book_unique_id, {})
    attended_day = dict(existing.get("AttendedDay", {}))
    attended_day[day_key] = now
    database.upsert_attendance_book(account_id, book_unique_id, attended_day)

    return {
        "AttendanceHistoryDB": {
            "AccountServerId": account_id,
            "AttendanceBookUniqueId": book_unique_id,
            "AttendedDay": attended_day,
        },
        "ParcelResultDB": None,
    }


def _handle_attendance_book_reward(req: dict, account_id: int) -> dict:
    """Protocol 9002 - Attendance_BookReward: 出席ボーナス受取 + 履歴保存

    クライアントはこのレスポンスの AttendanceHistoryDBs でローカルキャッシュを
    完全に置き換えるため、今回クレームした day だけでなく全 book の全 step を
    マージした完全な履歴を返す必要がある。

    クレームロジック:
    - 既にクレーム済みの step は idempotent にスキップ (二重受取防止)
    - プライベートサーバーのため同日制限は撤廃 (複数dayを同日に受取可能)
    """
    from models import now_iso, now_ticks
    from handlers.account import _BOOK_MAP, _format_history

    day_by_book = req.get("DayByBookUniqueId") or {}  # {"1": 0} など
    now = now_iso()

    # 既存履歴を取得
    all_history = database.get_attendance_history(account_id)
    history_by_book = {h.get("AttendanceBookUniqueId"): h for h in all_history}

    for book_id_str, day in day_by_book.items():
        book_unique_id = int(book_id_str)
        step = int(day) if day is not None else 0
        day_key = str(step + 1)

        existing = history_by_book.get(book_unique_id, {})
        attended_day = dict(existing.get("AttendedDay", {}))

        # 既にクレーム済みの step は idempotent にスキップ
        if day_key in attended_day:
            continue

        # BookSize を超えるクレームを防止
        book_def = _BOOK_MAP.get(book_unique_id)
        if book_def and len(attended_day) >= book_def.get("BookSize", 10):
            continue

        # AttendedDay に追加して book 単位で丸ごと保存
        attended_day[day_key] = now
        database.upsert_attendance_book(account_id, book_unique_id, attended_day)

        # ローカルキャッシュも更新 (同一リクエスト内の次の book 用)
        if book_unique_id not in history_by_book:
            history_by_book[book_unique_id] = {
                "AttendanceBookUniqueId": book_unique_id,
                "AttendedDay": attended_day,
            }
        else:
            history_by_book[book_unique_id]["AttendedDay"] = attended_day

    # DB から今回クレームした book の全履歴を取得
    claimed_book_ids = {int(k) for k in day_by_book.keys()}
    all_history = database.get_attendance_history(account_id)
    filtered_history = [h for h in all_history if h.get("AttendanceBookUniqueId") in claimed_book_ids]

    # AttendanceBookRewards: クレームされた book の完全な定義を返す (公式形式)
    claimed_books = [_BOOK_MAP[bid] for bid in claimed_book_ids if bid in _BOOK_MAP]

    return {
        "AttendanceBookRewards": claimed_books,
        "AttendanceHistoryDBs": _format_history(account_id, filtered_history),
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 12,
    }


def _handle_emblem_acquire(req: dict, account_id: int) -> dict:
    """Protocol 46002 - Attachment_EmblemAcquire: エンブレム一括取得"""
    unique_ids = req.get("UniqueIds", [])
    receive_date = "2024-01-01T00:00:00"
    emblem_dbs = [{"UniqueId": uid, "ReceiveDate": receive_date} for uid in unique_ids]
    return {"EmblemDBs": emblem_dbs}


# ── ダンジョン系 共通定数 ───────────────────────────────────────────────────
_DUNGEON_TIME_LIMIT_SEC = 150  # Excel なし時のデフォルトクリア時間制限 (秒)


def _consume_ticket(cd: dict, *keys: str) -> bool:
    """優先順に ticket を 1 消費し、消費できたら True を返す"""
    for key in keys:
        if cd.get(key, 0) > 0:
            cd[key] -= 1
            return True
    return False


def _dungeon_star_base(summary: dict):
    """Summary から共通スター判定値を返す (is_win, all_alive, clear_sec)"""
    is_win    = summary.get("Winner") == "Group01" or summary.get("EndType", 0) == 4
    end_frame = summary.get("EndFrame", 0)
    clear_sec = end_frame / 30.0 if end_frame > 0 else 9999
    heroes    = summary.get("Group01Summary", {}).get("Heroes", [])
    all_alive = all(h.get("DeadFrame", -1) == -1 for h in heroes) if heroes else True
    return is_win, all_alive, clear_sec


def _handle_week_dungeon_enter(req: dict, account_id: int) -> dict:
    """Protocol 23001 - WeekDungeon_EnterBattle (特別依頼 / 指名手配): チケット消費"""
    currency = database.get_currency(account_id)
    cd = currency.setdefault("CurrencyDict", {})

    # ChaserTotalTicket → 旧世代個別チケット の順で消費
    if _consume_ticket(cd, "ChaserTotalTicket",
                       "WeekDungeonChaserATicket", "WeekDungeonChaserBTicket",
                       "WeekDungeonChaserCTicket", "WeekDungeonBloodTicket",
                       "WeekDungeonFindGiftTicket"):
        database.update_currency(account_id, currency)
        currency = database.get_currency(account_id)

    return {
        "Protocol": 23001,
        "ParcelResultDB": {"AccountCurrencyDB": currency},
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def _handle_week_dungeon_result(req: dict, account_id: int) -> dict:
    """Protocol 23002 - WeekDungeon_BattleResult (特別依頼 / 指名手配): スター計算"""
    stage_id           = req.get("StageUniqueId", 0)
    is_win, all_alive, clear_sec = _dungeon_star_base(req.get("Summary", {}))

    # StarGoalRecord: {StarGoalType(int): 達成回数}
    # Clear=2, AllAlive=1, ClearTimeInSec=4
    history = {
        "StageUniqueId":  stage_id,
        "StarGoalRecord": {
            "2": 1 if is_win else 0,
            "1": 1 if (is_win and all_alive) else 0,
            "4": 1 if (is_win and clear_sec <= _DUNGEON_TIME_LIMIT_SEC) else 0,
        },
        "IsCleardEver": is_win,
    }

    currency   = database.get_currency(account_id)
    account_db = database.get_account(account_id)
    parcel = {
        "AccountDB":         account_db,
        "AccountCurrencyDB": currency,
        "DisplaySequence":   [],
        "ParcelForMission":  [],
    }

    return {
        "Protocol":                  23002,
        "WeekDungeonStageHistoryDB": history,
        "LevelUpCharacterDBs":       [],
        "ParcelResultDB":            parcel,
        "ServerTimeTicks":           now_ticks(),
        "ServerNotification":        8,
        "MissionProgressDBs":        [],
        "EventMissionProgressDBDict": {},
    }


def _handle_school_dungeon_enter(req: dict, account_id: int) -> dict:
    """Protocol 38001 - SchoolDungeon_EnterBattle (学園交流会): チケット消費"""
    currency = database.get_currency(account_id)
    cd = currency.setdefault("CurrencyDict", {})

    # SchoolDungeonTotalTicket → 旧世代個別チケット の順で消費
    if _consume_ticket(cd, "SchoolDungeonTotalTicket",
                       "SchoolDungeonATicket", "SchoolDungeonBTicket",
                       "SchoolDungeonCTicket"):
        database.update_currency(account_id, currency)
        currency = database.get_currency(account_id)

    return {
        "Protocol":     38001,
        "ParcelResultDB": {"AccountCurrencyDB": currency},
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def _handle_school_dungeon_result(req: dict, account_id: int) -> dict:
    """Protocol 38002 - SchoolDungeon_BattleResult (学園交流会): スター計算"""
    stage_id           = req.get("StageUniqueId", 0)
    is_win, all_alive, clear_sec = _dungeon_star_base(req.get("Summary", {}))

    star1 = is_win
    star2 = is_win and all_alive
    star3 = is_win and clear_sec <= _DUNGEON_TIME_LIMIT_SEC
    best  = sum([star1, star2, star3])

    # SchoolDungeonStageHistoryDB は Star1Flag/Star2Flag/Star3Flag 形式
    history = {
        "StageUniqueId":  stage_id,
        "BestStarRecord": best,
        "StarFlags":      [star1, star2, star3],
        "Star1Flag":      star1,
        "Star2Flag":      star2,
        "Star3Flag":      star3,
        "IsClearedEver":  is_win,
    }

    currency   = database.get_currency(account_id)
    account_db = database.get_account(account_id)
    parcel = {
        "AccountDB":         account_db,
        "AccountCurrencyDB": currency,
        "DisplaySequence":   [],
        "ParcelForMission":  [],
    }

    return {
        "Protocol":                    38002,
        "SchoolDungeonStageHistoryDB": history,
        "LevelUpCharacterDBs":         [],
        "ParcelResultDB":              parcel,
        "ServerTimeTicks":             now_ticks(),
        "ServerNotification":          8,
        "MissionProgressDBs":          [],
        "EventMissionProgressDBDict":  {},
    }


HANDLERS = {
    PROTOCOL_NETWORKTIME_SYNC:      handle_network_time,
    PROTOCOL_OPENCONDITION_LIST:    handle_open_condition_list,
    PROTOCOL_OPENCONDITION_SET:     handle_open_condition_set,
    PROTOCOL_TOAST_LIST:            handle_toast_list,
    PROTOCOL_SESSION_INFO:          handle_session_info,
    # Stubs for rarely-used lightweight protocols
    1016: lambda req, aid: {},  # Account_ReportXignCodeCheater
    1017: lambda req, aid: {},  # Account_DismissRepurchasablePopup
    1018: lambda req, aid: {},  # Account_InvalidateToken
    1020: lambda req, aid: {"CheckAdultAgree": True},  # VerifyCheckAdultAgree
    1021: lambda req, aid: {},  # SetCheckAdultAgree
    1023: lambda req, aid: {},  # Account_RequestBirthdayMail
    1024: lambda req, aid: {"AccountLevelRewardIds": []},
    1025: lambda req, aid: {"ReceivedAccountLevelRewardIds": [], "ParcelResultDB": None},
    10000: lambda req, aid: {},  # SkipHistory_List
    18001: lambda req, aid: {},  # SkipHistory_Save
    19000: _handle_scenario_list,
    19001: _handle_scenario_clear,
    19002: _handle_scenario_group_history_update,
    16001: lambda req, aid: {},  # Notification
    9000: lambda req, aid: _handle_attendance_list(req, aid),
    9001: _handle_attendance_reward,
    9002: _handle_attendance_book_reward,

    # ── ダンジョン系 ──────────────────────────────────────────────
    # WeekDungeon (23000-23xxx)
    23000: lambda req, aid: {"AdditionalStageIdList": [], "WeekDungeonStageHistoryDBList": []},
    23001: _handle_week_dungeon_enter,
    23002: _handle_week_dungeon_result,
    23003: lambda req, aid: {"ParcelResultDB": None},          # Retreat

    # SchoolDungeon (38000-38xxx) - 学園交流会
    38000: lambda req, aid: {"SchoolDungeonStageHistoryDBList": []},
    38001: _handle_school_dungeon_enter,
    38002: _handle_school_dungeon_result,
    38003: lambda req, aid: {"ParcelResultDB": None},          # Retreat

    # TimeAttackDungeon (39000-39xxx)
    39000: lambda req, aid: {"RoomDBs": [], "PreviousRoomDB": None},  # Lobby
    39001: lambda req, aid: {"RoomDB": None},                  # CreateBattle
    39002: lambda req, aid: {"AssistCharacterDB": None},       # EnterBattle
    39003: lambda req, aid: {"RoomDB": None, "TotalPoint": 0, "DefaultPoint": 0, "TimePoint": 0, "ParcelResultDB": None},  # EndBattle
    39004: lambda req, aid: {},                                # GiveUp
    39006: lambda req, aid: {"SeasonDB": None},                # Season

    # MultiFloorRaid (49000-49xxx)
    49000: lambda req, aid: {"MultiFloorRaidLobbyDB": None},   # Sync/Login
    49001: lambda req, aid: {"RoomDB": None},                  # CreateBattle
    49002: lambda req, aid: {},                                 # EnterBattle
    49003: lambda req, aid: {"MultiFloorRaidLobbyDB": None, "ParcelResultDB": None},  # EndBattle
    49004: lambda req, aid: {"MultiFloorRaidSeasonDB": None},  # SeasonInfo

    # ── MemoryLobby (12000-12xxx) ────────────────────────────────────────
    # 12000: MemoryLobby_List — 生徒画面から戻る際に呼ばれる
    12000: lambda req, aid: {"MemoryLobbyDBs": database.get_memory_lobbies(aid)},
    # 12001: MemoryLobby_SetMain
    12001: lambda req, aid: {},

    # ── Clan (28xxx) ──────────────────────────────────────────────────
    28016: lambda req, aid: {"ClanAssistSlotDBs": []},              # Clan_MyAssistList
    28020: lambda req, aid: {                                        # Clan_AllAssistList
        "AssistCharacterDBs": [],
        "AssistCharacterRentHistoryDBs": [],
        "ClanDBId": 777,
    },

    # ── Attachment / Emblem (46000-46xxx) ──────────────────────────────
    # 46000 は LoginSync の SyncProtocols に含まれ同期済み。念のため単独呼び出しにも対応
    46000: lambda req, aid: {
        "AccountAttachmentDB": {"AccountId": aid, "EmblemUniqueId": 5100001}
    },
    # 46001: 解放済みエンブレムリスト (デフォルトエンブレムのみ保持)
    46001: lambda req, aid: {
        "EmblemDBs": [{"UniqueId": 5100001, "ReceiveDate": "2024-01-01T00:00:00"}]
    },
    # 46002: エンブレム一括取得 — リクエストの UniqueIds をそのまま返す
    46002: _handle_emblem_acquire,
    # 46003: エンブレム装備変更
    46003: lambda req, aid: {
        "AttachmentDB": {"AccountId": aid, "EmblemUniqueId": req.get("UniqueId", 5100001)}
    },
}
