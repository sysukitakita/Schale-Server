"""handlers/raid.py - 総力戦 (Raid) プロトコルのハンドラ群

Shittim-Server の RaidHandler / RaidManager を参考に実装。
大決戦 (eliminate_raid.py) と同様のアーキテクチャで構成。
"""

import json
import os
from datetime import datetime, timedelta
from models import now_ticks, now_iso
import db as database

_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ── 総力戦設定 (コマンドで変更可能) ─────────────────────────────
_DEFAULT_BOSS_GROUP = "Binah"
_CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "raid_config.json")

_config = {
    "season_id": 90,
    "boss_group": _DEFAULT_BOSS_GROUP,
    "raid_unique_id": 1011106,
}


def _load_config():
    global _config
    if os.path.isfile(_CONFIG_FILE):
        try:
            with open(_CONFIG_FILE, encoding="utf-8") as f:
                saved = json.load(f)
            _config.update(saved)
        except Exception:
            pass


def _save_config():
    with open(_CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(_config, f, ensure_ascii=False, indent=2)


def get_config() -> dict:
    """コマンドシステムからアクセス用"""
    return _config


def set_config(key: str, value):
    """コマンドシステムからアクセス用"""
    _config[key] = value
    _save_config()


# 起動時に設定ファイルを読み込み
_load_config()

_SEASONS_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "raid_seasons.json")


def _resp_base():
    return {
        "ServerTimeTicks": now_ticks(),
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
        "ServerNotification": 8,
    }


def _make_lobby_info(account_id: int) -> dict:
    """SingleRaidLobbyInfoDB を生成"""
    now = datetime.now()
    season_start = now - timedelta(hours=3)
    season_end = now + timedelta(days=4)
    settlement_end = now + timedelta(days=5)
    next_start = now + timedelta(days=30)

    boss_group = _config.get("boss_group", _DEFAULT_BOSS_GROUP)

    # ボスグループの最高難易度を Torment(6) に設定
    # JP版 Difficulty: Normal=0, Hard=1, VeryHard=2, Hardcore=3, Extreme=4, Insane=5, Torment=6, Lunatic=7
    playable = {boss_group: 6}

    # DB から既存のロビー情報を読み込み (スコア等を保持)
    existing = database.get_raid_lobby_v2(account_id)
    if existing:
        best_point = existing.get("BestRankingPoint", 0)
        total_point = existing.get("TotalRankingPoint", 0)
        clear_diff = existing.get("ClearDifficulty", [])
        sweep_points = existing.get("SweepPointByRaidUniqueId", {})
    else:
        best_point = 0
        total_point = 0
        clear_diff = []
        sweep_points = {}

    lobby = {
        "SeasonId": _config["season_id"],
        "Tier": 1,
        "Ranking": 1,
        "BestRankingPoint": best_point,
        "TotalRankingPoint": total_point,
        "ReceivedRankingRewardId": 0,
        "ReceiveRewardIds": [],
        "ReceiveLimitedRewardIds": [],
        "PlayableHighestDifficulty": playable,
        "SweepPointByRaidUniqueId": sweep_points,
        "SeasonStartDate": season_start.strftime("%Y-%m-%dT%H:%M:%S"),
        "SeasonEndDate": season_end.strftime("%Y-%m-%dT%H:%M:%S"),
        "SettlementEndDate": settlement_end.strftime("%Y-%m-%dT%H:%M:%S"),
        "NextSeasonId": _config["season_id"] + 1,
        "NextSeasonStartDate": next_start.strftime("%Y-%m-%dT%H:%M:%S"),
        "NextSeasonEndDate": (next_start + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S"),
        "NextSettlementEndDate": (next_start + timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%S"),
        "RemainFailCompensation": {"0": True},
        "CanReceiveRankingReward": False,
        "ParticipateCharacterServerIds": [],
        "PlayingRaidDB": None,
        "ClearDifficulty": clear_diff,
    }

    database.upsert_raid_lobby(account_id, lobby)
    return lobby


# ── レイドDB / バトルDB 生成ヘルパー ──────────────────────────
_raid_counter = 2000


def _next_raid_id():
    global _raid_counter
    _raid_counter += 1
    return _raid_counter


def _make_raid_db(account_id: int, raid_unique_id: int, is_practice: bool,
                   boss_difficulty: int = 4) -> dict:
    """RaidDB を生成"""
    account = database.get_account(account_id) or {}
    now = datetime.now()
    nickname = account.get("Nickname", "Sensei")
    boss_hp = 10_000_000  # デフォルトHP
    return {
        "ServerId": _next_raid_id(),
        "ContentType": 10,  # ContentType.Raid
        "RaidState": 1,  # RaidStatus.Playing
        "SeasonId": _config["season_id"],
        "UniqueId": raid_unique_id,
        "SecretCode": "0",
        "Begin": now.strftime("%Y-%m-%dT%H:%M:%S"),
        "End": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S"),
        "OwnerAccountServerId": account_id,
        "OwnerNickname": nickname,
        "PlayerCount": 1,
        "BossGroup": _config.get("boss_group", _DEFAULT_BOSS_GROUP),
        "BossDifficulty": boss_difficulty,
        "LastBossIndex": 0,
        "Tags": [],
        "IsPractice": is_practice,
        "AccountLevelWhenCreateDB": account.get("Level", 90),
        "ParticipateCharacterServerIds": {},
        "IsEnterRoom": False,
        "SessionHitPoint": 0,
        "ClanAssistUsed": False,
        "Owner": {
            "AccountId": account_id,
            "AccountName": nickname,
            "CharacterId": account.get("RepresentCharacterServerId", 0),
            "DamageCollection": [],
        },
        "RaidBossDBs": [
            {
                "ContentType": 10,  # ContentType.Raid
                "BossIndex": 0,
                "BossCurrentHP": boss_hp,
                "BossGroggyPoint": 0,
            }
        ],
    }


def _make_battle_db(account_id: int, raid_unique_id: int) -> dict:
    """RaidBattleDB を生成"""
    account = database.get_account(account_id) or {}
    nickname = account.get("Nickname", "Sensei")
    boss_hp = 10_000_000  # デフォルトHP
    return {
        "ContentType": 10,  # ContentType.Raid
        "RaidUniqueId": raid_unique_id,
        "RaidBossIndex": 0,
        "CurrentBossHP": boss_hp,
        "CurrentBossGroggy": 0,
        "CurrentBossAIPhase": 0,
        "BIEchelon": "",
        "IsClear": False,
        "SubPartsHPs": [],
        "RaidMembers": [
            {
                "AccountId": account_id,
                "AccountName": nickname,
                "CharacterId": account.get("RepresentCharacterServerId", 0),
                "DamageCollection": [],
            }
        ],
    }


# ── ハンドラ ──────────────────────────────────────────────────

# 進行中レイド状態 (メモリ内) — account_id → {"raid_db", "battle_db", ...}
_active_raids: dict[int, dict] = {}


def handle_login(req: dict, account_id: int) -> dict:
    """Protocol 17018 - Raid_Login"""
    r = _resp_base()
    r["SeasonType"] = 1  # RaidSeasonType.Open
    r["CanReceiveRankingReward"] = False
    r["LastSettledRanking"] = 0
    r["LastSettledTier"] = 0
    return r


def handle_lobby(req: dict, account_id: int) -> dict:
    """Protocol 17014 - Raid_Lobby"""
    lobby = _make_lobby_info(account_id)
    currency = database.get_currency(account_id)
    r = _resp_base()
    r["SeasonType"] = 1  # RaidSeasonType.Open
    r["RaidLobbyInfoDB"] = lobby
    r["AccountCurrencyDB"] = currency
    return r


def _create_raid_state(req: dict, account_id: int) -> dict:
    """レイドインスタンスを生成し、チケットを消費する (Create/Enter共通)"""
    raid_unique_id = req.get("RaidUniqueId", _config["raid_unique_id"])
    is_practice = req.get("IsPractice", False)
    boss_difficulty = req.get("Difficulty", 4)
    print(f"[RAID] _create_raid_state: uid={account_id} unique_id={raid_unique_id} "
          f"is_practice={is_practice} difficulty={boss_difficulty}")
    # Difficulty がクライアントから文字列で来る場合の変換
    if isinstance(boss_difficulty, str):
        diff_map = {"Normal": 1, "Hard": 2, "VeryHard": 3, "HardCore": 4,
                     "Extreme": 5, "Insane": 6, "Lunatic": 4}
        boss_difficulty = diff_map.get(boss_difficulty, 4)

    # チケット消費 (練習戦はチケット不要)
    if not is_practice:
        currency = database.get_currency(account_id)
        cd = currency.get("CurrencyDict", {})
        ticket_before = cd.get("RaidTicket", 0)
        if ticket_before > 0:
            cd["RaidTicket"] = ticket_before - 1
            ut = currency.get("UpdateTimeDict", {})
            ut["RaidTicket"] = now_iso()
            database.update_currency(account_id, currency)
            print(f"[RAID] チケット消費: RaidTicket {ticket_before} → {ticket_before - 1}")
        else:
            print(f"[RAID] チケット不足: RaidTicket={ticket_before} (消費スキップ)")
    else:
        print(f"[RAID] 練習戦のためチケット消費なし")

    raid_db = _make_raid_db(account_id, raid_unique_id, is_practice, boss_difficulty)
    battle_db = _make_battle_db(account_id, raid_unique_id)

    _active_raids[account_id] = {
        "raid_db": raid_db,
        "battle_db": battle_db,
        "is_practice": is_practice,
        "raid_unique_id": raid_unique_id,
        "boss_difficulty": boss_difficulty,
        "time_bonus": 0,
    }

    # ロビーの PlayingRaidDB を更新
    lobby = database.get_raid_lobby_v2(account_id)
    if lobby:
        lobby["PlayingRaidDB"] = raid_db
        database.upsert_raid_lobby(account_id, lobby)

    return _active_raids[account_id]


def handle_create_battle(req: dict, account_id: int) -> dict:
    """Protocol 17004 - Raid_CreateBattle"""
    print(f"[RAID] >>> handle_create_battle called")
    state = _create_raid_state(req, account_id)

    currency = database.get_currency(account_id)
    r = _resp_base()
    r["RaidDB"] = state["raid_db"]
    r["RaidBattleDB"] = state["battle_db"]
    r["AccountCurrencyDB"] = currency
    r["AssistCharacterDB"] = None
    return r


def handle_enter_battle(req: dict, account_id: int) -> dict:
    """Protocol 17005 - Raid_EnterBattle"""
    print(f"[RAID] >>> handle_enter_battle called")
    state = _active_raids.get(account_id)
    # CreateBattle が呼ばれていない場合はここで生成 + チケット消費
    if not state:
        print(f"[RAID] EnterBattle: active_raid なし → _create_raid_state で生成")
        state = _create_raid_state(req, account_id)
    else:
        print(f"[RAID] EnterBattle: 既存の active_raid を使用")

    currency = database.get_currency(account_id)
    r = _resp_base()
    r["RaidDB"] = state["raid_db"]
    r["RaidBattleDB"] = state["battle_db"]
    r["AccountCurrencyDB"] = currency
    r["AssistCharacterDB"] = None
    return r


def handle_end_battle(req: dict, account_id: int) -> dict:
    """Protocol 17007 - Raid_EndBattle"""
    state = _active_raids.get(account_id, {})
    is_practice = req.get("IsPractice", state.get("is_practice", False))
    print(f"[RAID] >>> handle_end_battle called: has_state={bool(state)} is_practice={is_practice}")

    # スコア計算 (簡易版: EndFrame ベース)
    summary = req.get("Summary", {})
    end_frame = summary.get("EndFrame", 0)
    time_bonus = state.get("time_bonus", 0) + end_frame

    # 固定スコア (ステージExcelが無いため簡易計算)
    time_score = max(0, 100000 - int(time_bonus / 30) * 100)
    hp_score = 500000
    default_score = 200000
    ranking_point = time_score + hp_score + default_score

    # スコアをロビーに反映
    lobby = database.get_raid_lobby_v2(account_id) or {}
    if not is_practice:
        best = lobby.get("BestRankingPoint", 0)
        total = lobby.get("TotalRankingPoint", 0)
        lobby["BestRankingPoint"] = max(best, ranking_point)
        lobby["TotalRankingPoint"] = total + ranking_point

        # ClearDifficulty を更新 (クリアした難易度を数値で記録)
        # JP版 Difficulty enum: Normal=0, Hard=1, VeryHard=2, Hardcore=3,
        #   Extreme=4, Insane=5, Torment=6, Lunatic=7
        boss_difficulty = state.get("boss_difficulty", 0)
        clear_diff = lobby.get("ClearDifficulty", [])
        if boss_difficulty not in clear_diff:
            clear_diff.append(boss_difficulty)
        lobby["ClearDifficulty"] = clear_diff

        # SweepPointByRaidUniqueId を更新 (掃討の有効化に必須)
        raid_uid = str(state.get("raid_unique_id", _config["raid_unique_id"]))
        sweep = lobby.get("SweepPointByRaidUniqueId", {})
        sweep[raid_uid] = max(sweep.get(raid_uid, 0), ranking_point)
        lobby["SweepPointByRaidUniqueId"] = sweep

    # ロビーの PlayingRaidDB をクリア
    lobby["PlayingRaidDB"] = None
    database.upsert_raid_lobby(account_id, lobby)

    # レイド状態をクリア
    _active_raids.pop(account_id, None)

    currency = database.get_currency(account_id)
    r = _resp_base()
    r["RankingPoint"] = ranking_point
    r["BestRankingPoint"] = ranking_point
    r["ClearTimePoint"] = time_score
    r["HPPercentScorePoint"] = hp_score
    r["DefaultClearPoint"] = default_score
    # ParcelResultDB — dump.cs の全フィールドに対応した正しい型で返す
    # List<T> → [], Dictionary<K,V> → {}, nullable → null, Int64 → 0
    r["ParcelResultDB"] = {
        "AccountDB": None,
        "AcademyLocationDBs": [],
        "AccountCurrencyDB": currency,
        "CharacterDBs": [],
        "WeaponDBs": [],
        "CostumeDBs": [],
        "TSSCharacterDBs": [],
        "EquipmentDBs": {},
        "RemovedEquipmentIds": [],
        "ItemDBs": {},
        "RemovedItemIds": [],
        "FurnitureDBs": {},
        "RemovedFurnitureIds": [],
        "IdCardBackgroundDBs": {},
        "EmblemDBs": [],
        "StickerDBs": [],
        "MemoryLobbyDBs": [],
        "CharacterNewUniqueIds": [],
        "SecretStoneCharacterIdAndCounts": {},
        "DisplaySequence": [],
        "ParcelForMission": [],
        "ParcelResultStepInfoList": [],
        "BaseAccountExp": 0,
        "AdditionalAccountExp": 0,
        "NewbieBoostAccountExp": 0,
        "GachaResultCharacters": [],
    }
    print(f"[RAID] EndBattle response: RankingPoint={ranking_point} "
          f"BestRankingPoint={ranking_point} ClearTimePoint={time_score} "
          f"HPPercentScorePoint={hp_score} DefaultClearPoint={default_score}")
    print(f"[RAID] EndBattle RaidTicket in response: {currency.get('CurrencyDict', {}).get('RaidTicket', '?')}")
    return r


def handle_give_up(req: dict, account_id: int) -> dict:
    """Protocol 17015 - Raid_GiveUp"""
    _active_raids.pop(account_id, None)
    lobby = database.get_raid_lobby_v2(account_id) or {}
    if lobby:
        lobby["PlayingRaidDB"] = None
        database.upsert_raid_lobby(account_id, lobby)
    r = _resp_base()
    r["Tier"] = 1
    r["RaidGiveUpDB"] = {
        "Ranking": 1,
        "RankingPoint": lobby.get("TotalRankingPoint", 0),
        "BestRankingPoint": lobby.get("BestRankingPoint", 0),
    }
    r["ParcelResultDB"] = None
    return r


def handle_season_info(req: dict, account_id: int) -> dict:
    """Protocol 17012 - Raid_SeasonInfo"""
    now = datetime.now()
    r = _resp_base()
    r["SeasonId"] = _config["season_id"]
    r["StartDate"] = (now - timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%S")
    r["EndDate"] = (now + timedelta(days=4)).strftime("%Y-%m-%dT%H:%M:%S")
    r["SettlementEndDate"] = (now + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%S")
    r["RaidBossDBs"] = []
    return r


def handle_sweep(req: dict, account_id: int) -> dict:
    """Protocol 17019 - Raid_Sweep"""
    currency = database.get_currency(account_id)
    r = _resp_base()
    r["ParcelResultDB"] = {
        "AccountCurrencyDB": currency,
        "ItemDBs": {},
        "CharacterDBs": [],
    }
    return r


def handle_opponent_list(req: dict, account_id: int) -> dict:
    """Protocol 17016 - Raid_OpponentList"""
    r = _resp_base()
    r["OpponentUserDBs"] = []
    return r


def handle_ranking_index(req: dict, account_id: int) -> dict:
    """Protocol 17021 - Raid_RankingIndex"""
    r = _resp_base()
    r["RankBrackets"] = []
    return r


HANDLERS = {
    17000: lambda req, aid: {**_resp_base(), "RaidBossDBs": [], "MyRaidLobbyInfoDB": _make_lobby_info(aid)},  # Raid_List
    17001: lambda req, aid: {**_resp_base(), "RaidCompleteDBs": []},                                          # Raid_CompleteList
    17002: lambda req, aid: {**_resp_base(), "RaidDetailDB": None},                                           # Raid_Detail
    17003: lambda req, aid: {**_resp_base(), "RaidBossDBs": []},                                              # Raid_Search
    17004: handle_create_battle,                                                                               # Raid_CreateBattle
    17005: handle_enter_battle,                                                                                # Raid_EnterBattle
    17006: lambda req, aid: _resp_base(),                                                                      # Raid_BattleUpdate
    17007: handle_end_battle,                                                                                  # Raid_EndBattle
    17008: lambda req, aid: {**_resp_base(), "ParcelResultDB": None},                                         # Raid_Reward
    17009: lambda req, aid: {**_resp_base(), "ParcelResultDB": None},                                         # Raid_RewardAll
    17010: lambda req, aid: {**_resp_base(), "AccountCurrencyDB": database.get_currency(aid)},                # Raid_Revive
    17011: lambda req, aid: _resp_base(),                                                                      # Raid_Share
    17012: handle_season_info,                                                                                 # Raid_SeasonInfo
    17013: lambda req, aid: {**_resp_base(), "ParcelResultDB": None},                                         # Raid_SeasonReward
    17014: handle_lobby,                                                                                       # Raid_Lobby
    17015: handle_give_up,                                                                                     # Raid_GiveUp
    17016: handle_opponent_list,                                                                                # Raid_OpponentList
    17017: lambda req, aid: {**_resp_base(), "IsRankingRewardReceived": True, "ParcelResultDB": None},        # Raid_RankingReward
    17018: handle_login,                                                                                       # Raid_Login
    17019: handle_sweep,                                                                                       # Raid_Sweep
    17020: lambda req, aid: {**_resp_base(), "RaidTeamSettingDBsDict": {}},                                   # Raid_GetBestTeam
    17021: handle_ranking_index,                                                                                # Raid_RankingIndex
}
