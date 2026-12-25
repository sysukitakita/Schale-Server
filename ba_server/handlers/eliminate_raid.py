"""handlers/eliminate_raid.py - 大決戦 (EliminateRaid) プロトコルのハンドラ群

Shittim-Server の EliminateRaidHandler / EliminateRaidManager を参考に実装。
"""

import json
import os
from datetime import datetime, timedelta
from models import now_ticks, now_iso
import db as database

_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ── 大決戦設定 (コマンドで変更可能) ─────────────────────────────
# デフォルトのボスグループ名 (3属性)
_DEFAULT_BOSS_GROUPS = [
    "Hieronymus_Street_HeavyArmor",
    "Hieronymus_Street_Unarmed",
    "Hieronymus_Street_LightArmor",
]
_CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "eliminate_raid_config.json")

_config = {
    "season_id": 34,
    "boss_groups": list(_DEFAULT_BOSS_GROUPS),
    "raid_unique_id": 2041101,  # デフォルトボスステージID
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

_SEASONS_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "eliminate_raid_seasons.json")


def _get_season_reward_ids(season_id: int) -> list:
    """eliminate_raid_seasons.json から該当シーズンの報酬IDを取得"""
    if not os.path.isfile(_SEASONS_JSON):
        return []
    try:
        with open(_SEASONS_JSON, encoding="utf-8") as f:
            data = json.load(f)
        for s in data.get("seasons", []):
            if s.get("SeasonId") == season_id:
                return s.get("SeasonRewardIds", [])
    except Exception:
        pass
    return []


def _resp_base():
    return {
        "ServerTimeTicks": now_ticks(),
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
        "ServerNotification": 8,
    }


def _make_lobby_info(account_id: int) -> dict:
    """EliminateRaidLobbyInfoDB を生成"""
    now = datetime.now()
    season_start = now - timedelta(hours=3)
    season_end = now + timedelta(days=4)
    settlement_end = now + timedelta(days=5)
    next_start = now + timedelta(days=30)

    boss_groups = _config.get("boss_groups", _DEFAULT_BOSS_GROUPS)

    # 全ボスグループの最高難易度を Lunatic(7) に設定
    playable = {bg: 7 for bg in boss_groups}
    best_per_group = {bg: 0 for bg in boss_groups}

    # DB から既存のロビー情報を読み込み (スコア等を保持)
    existing = database.get_eliminate_raid_lobby(account_id)
    if existing:
        best_per_group.update(existing.get("BestRankingPointPerBossGroup", {}))
        best_point = existing.get("BestRankingPoint", 0)
        total_point = existing.get("TotalRankingPoint", 0)
        sweep_points = existing.get("SweepPointByRaidUniqueId", {})
    else:
        best_point = 0
        total_point = 0
        sweep_points = {}

    lobby = {
        "SeasonId": _config["season_id"],
        "Tier": 1,
        "Ranking": 1,
        "BestRankingPoint": best_point,
        "TotalRankingPoint": total_point,
        "ReceivedRankingRewardId": 0,
        "ReceiveRewardIds": [],
        "PlayableHighestDifficulty": playable,
        "SweepPointByRaidUniqueId": sweep_points,
        "SeasonStartDate": season_start.strftime("%Y-%m-%dT%H:%M:%S"),
        "SeasonEndDate": season_end.strftime("%Y-%m-%dT%H:%M:%S"),
        "SettlementEndDate": settlement_end.strftime("%Y-%m-%dT%H:%M:%S"),
        "NextSeasonId": _config["season_id"] + 1,
        "NextSeasonStartDate": next_start.strftime("%Y-%m-%dT%H:%M:%S"),
        "NextSeasonEndDate": (next_start + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S"),
        "NextSettlementEndDate": (next_start + timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%S"),
        "RemainFailCompensation": {"0": True, "1": True, "2": True},
        "BestRankingPointPerBossGroup": best_per_group,
        "OpenedBossGroups": boss_groups,
        "ReceiveLimitedRewardIds": [],
        "CanReceiveRankingReward": False,
        "ParticipateCharacterServerIds": [],
        "PlayingRaidDB": None,
        "ClanAssistUseInfo": None,
    }

    database.upsert_eliminate_raid_lobby(account_id, lobby)
    return lobby


# ── レイドDB / バトルDB 生成ヘルパー ──────────────────────────
_raid_counter = 1000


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
    boss_hp = 10_000_000  # デフォルトHP (ExcelDB無い場合のフォールバック)
    return {
        "ServerId": _next_raid_id(),
        "ContentType": 18,  # ContentType.EliminateRaid
        "RaidState": 1,  # RaidStatus.Playing
        "SeasonId": _config["season_id"],
        "UniqueId": raid_unique_id,
        "SecretCode": "0",
        "Begin": now.strftime("%Y-%m-%dT%H:%M:%S"),
        "End": (now + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S"),
        "OwnerAccountServerId": account_id,
        "OwnerNickname": nickname,
        "PlayerCount": 1,
        "BossGroup": _config.get("boss_groups", _DEFAULT_BOSS_GROUPS)[0] if _config.get("boss_groups") else "",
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
                "ContentType": 10,  # ContentType.Raid (Shittim準拠)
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
        "ContentType": 18,  # ContentType.EliminateRaid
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

def handle_login(req: dict, account_id: int) -> dict:
    """Protocol 45000 - EliminateRaid_Login"""
    existing = database.get_eliminate_raid_lobby(account_id)
    sweep_points = existing.get("SweepPointByRaidUniqueId", {}) if existing else {}
    r = _resp_base()
    r["SeasonType"] = 1  # RaidSeasonType.Open (0=None, 1=Open, 2=Close, 3=Settlement)
    r["CanReceiveRankingReward"] = False
    r["ReceiveLimitedRewardIds"] = []
    r["SweepPointByRaidUniqueId"] = sweep_points
    r["LastSettledRanking"] = 0
    r["LastSettledTier"] = 0
    return r


def handle_lobby(req: dict, account_id: int) -> dict:
    """Protocol 45001 - EliminateRaid_Lobby"""
    lobby = _make_lobby_info(account_id)
    currency = database.get_currency(account_id)
    r = _resp_base()
    r["SeasonType"] = 1  # RaidSeasonType.Open (0=None, 1=Open, 2=Close, 3=Settlement)
    r["RaidLobbyInfoDB"] = lobby
    r["AccountCurrencyDB"] = currency
    return r


# 進行中レイド状態 (メモリ内) — account_id → {"raid_db", "battle_db"}
_active_raids: dict[int, dict] = {}


def handle_create_battle(req: dict, account_id: int) -> dict:
    """Protocol 45004 - EliminateRaid_CreateBattle"""
    raid_unique_id = req.get("RaidUniqueId", _config["raid_unique_id"])
    is_practice = req.get("IsPractice", False)

    # チケット消費 (練習戦はチケット不要)
    if not is_practice:
        currency = database.get_currency(account_id)
        cd = currency.get("CurrencyDict", {})
        # EliminateTicketA → D の順に 1 消費
        consumed = False
        for ticket_key in ("EliminateTicketA", "EliminateTicketB",
                           "EliminateTicketC", "EliminateTicketD"):
            if cd.get(ticket_key, 0) > 0:
                cd[ticket_key] -= 1
                consumed = True
                break
        if consumed:
            from models import now_iso
            ut = currency.get("UpdateTimeDict", {})
            ut[ticket_key] = now_iso()
            database.update_currency(account_id, currency)

    raid_db = _make_raid_db(account_id, raid_unique_id, is_practice)
    battle_db = _make_battle_db(account_id, raid_unique_id)

    _active_raids[account_id] = {
        "raid_db": raid_db,
        "battle_db": battle_db,
        "is_practice": is_practice,
        "raid_unique_id": raid_unique_id,
        "time_bonus": 0,
    }

    # ロビーの PlayingRaidDB を更新 (Shittim準拠)
    lobby = database.get_eliminate_raid_lobby(account_id)
    if lobby:
        lobby["PlayingRaidDB"] = raid_db
        database.upsert_eliminate_raid_lobby(account_id, lobby)

    currency = database.get_currency(account_id)
    r = _resp_base()
    r["RaidDB"] = raid_db
    r["RaidBattleDB"] = battle_db
    r["AccountCurrencyDB"] = currency
    r["AssistCharacterDB"] = None
    return r


def handle_enter_battle(req: dict, account_id: int) -> dict:
    """Protocol 45005 - EliminateRaid_EnterBattle"""
    state = _active_raids.get(account_id)
    currency = database.get_currency(account_id)
    r = _resp_base()
    if state:
        r["RaidDB"] = state["raid_db"]
        r["RaidBattleDB"] = state["battle_db"]
    else:
        # フォールバック: 新規生成
        raid_unique_id = req.get("RaidUniqueId", _config["raid_unique_id"])
        r["RaidDB"] = _make_raid_db(account_id, raid_unique_id, False)
        r["RaidBattleDB"] = _make_battle_db(account_id, raid_unique_id)
    r["AccountCurrencyDB"] = currency
    r["AssistCharacterDB"] = None
    return r


def handle_end_battle(req: dict, account_id: int) -> dict:
    """Protocol 45004 - EliminateRaid_EndBattle"""
    state = _active_raids.get(account_id, {})
    is_practice = req.get("IsPractice", state.get("is_practice", False))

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
    if not is_practice:
        lobby = database.get_eliminate_raid_lobby(account_id) or {}
        best = lobby.get("BestRankingPoint", 0)
        total = lobby.get("TotalRankingPoint", 0)
        lobby["BestRankingPoint"] = max(best, ranking_point)
        lobby["TotalRankingPoint"] = total + ranking_point

        # SweepPointByRaidUniqueId を更新 (掃討の有効化に必須)
        raid_uid = str(state.get("raid_unique_id", _config["raid_unique_id"]))
        sweep = lobby.get("SweepPointByRaidUniqueId", {})
        sweep[raid_uid] = max(sweep.get(raid_uid, 0), ranking_point)
        lobby["SweepPointByRaidUniqueId"] = sweep

        database.upsert_eliminate_raid_lobby(account_id, lobby)

    # レイド状態をクリア
    _active_raids.pop(account_id, None)

    # ロビーの PlayingRaidDB をクリア
    lobby = database.get_eliminate_raid_lobby(account_id)
    if lobby:
        lobby["PlayingRaidDB"] = None
        database.upsert_eliminate_raid_lobby(account_id, lobby)

    r = _resp_base()
    r["RankingPoint"] = ranking_point
    r["BestRankingPoint"] = ranking_point
    r["ClearTimePoint"] = time_score
    r["HPPercentScorePoint"] = hp_score
    r["DefaultClearPoint"] = default_score
    return r


def handle_give_up(req: dict, account_id: int) -> dict:
    """Protocol 45007 - EliminateRaid_GiveUp"""
    state = _active_raids.pop(account_id, {})
    lobby = database.get_eliminate_raid_lobby(account_id) or {}
    # PlayingRaidDB をクリア
    if lobby:
        lobby["PlayingRaidDB"] = None
        database.upsert_eliminate_raid_lobby(account_id, lobby)
    r = _resp_base()
    r["Tier"] = 1
    r["RaidGiveUpDB"] = {
        "Ranking": 1,
        "RankingPoint": lobby.get("TotalRankingPoint", 0),
        "BestRankingPoint": lobby.get("BestRankingPoint", 0),
    }
    return r


def handle_reward(req: dict, account_id: int) -> dict:
    """Protocol 45006 - EliminateRaid_Reward"""
    currency = database.get_currency(account_id)
    r = _resp_base()
    r["ParcelResultDB"] = {
        "AccountCurrencyDB": currency,
        "ItemDBs": {},
    }
    return r


def handle_opponent_list(req: dict, account_id: int) -> dict:
    """Protocol 45010 - EliminateRaid_OpponentList"""
    r = _resp_base()
    r["OpponentUserDBs"] = []
    return r


def handle_ranking_index(req: dict, account_id: int) -> dict:
    """Protocol 45013 - EliminateRaid_RankingIndex"""
    r = _resp_base()
    r["RankBrackets"] = []
    return r


HANDLERS = {
    45000: handle_login,                                                                              # EliminateRaid_Login
    45001: handle_lobby,                                                                              # EliminateRaid_Lobby
    45002: handle_opponent_list,                                                                      # EliminateRaid_OpponentList
    45003: lambda req, aid: {**_resp_base(), "RaidTeamSettingDBsDict": {}},                           # EliminateRaid_GetBestTeam
    45004: handle_create_battle,                                                                      # EliminateRaid_CreateBattle
    45005: handle_enter_battle,                                                                       # EliminateRaid_EnterBattle
    45006: handle_end_battle,                                                                         # EliminateRaid_EndBattle
    45007: handle_give_up,                                                                            # EliminateRaid_GiveUp
    45008: lambda req, aid: {**_resp_base(), "TotalSeasonPoint": 0, "Rewards": [], "ParcelResultDB": None},  # EliminateRaid_Sweep
    45009: lambda req, aid: {**_resp_base(), "ParcelResultDB": None, "ReceiveRewardIds": []},         # EliminateRaid_SeasonReward
    45010: lambda req, aid: {**_resp_base(), "ReceivedRankingRewardId": 0, "ParcelResultDB": None},   # EliminateRaid_RankingReward
    45011: lambda req, aid: {**_resp_base(), "ParcelResultDB": None, "ReceiveRewardIds": []},         # EliminateRaid_LimitedReward
    45012: handle_ranking_index,                                                                      # EliminateRaid_RankingIndex
}
