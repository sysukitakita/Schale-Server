"""
models.py - ゲームデータモデル

Shittim-Server の各DBServer クラスに対応するPython側の辞書ファクトリ。
データはすべて dict として扱い、JSON シリアライズを容易にする。
"""

import time
from datetime import datetime, timezone


_JST_OFFSET_TICKS = 9 * 3600 * 10_000_000  # UTC+9 (JST) オフセット (100ns単位)


def now_ticks() -> int:
    """現在時刻を .NET DateTime.Ticks 形式 (100ns単位・JST基準) で返す
    公式 Blue Archive JP サーバーは JST で動作するため JST オフセットを加算する。
    """
    epoch_diff = 621355968000000000  # .NETエポック (0001-01-01) から Unixエポックまでのticks
    return int(time.time() * 10_000_000) + epoch_diff + _JST_OFFSET_TICKS


def now_iso() -> str:
    """JST の現在時刻を ISO 形式で返す (公式サーバーに合わせる)"""
    from datetime import timedelta
    jst = timezone(timedelta(hours=9))
    return datetime.now(jst).strftime("%Y-%m-%dT%H:%M:%S")


def normalize_attendance_history(history: list) -> list:
    """AttendanceHistoryDBs をレスポンス用に正規化する。

    同じゲームデイ (04:00 JST 基準) に複数の日がクレームされている場合、
    最大番号の日 (最新) のタイムスタンプを基準として、それより前の日を
    1ゲームデイずつ遡らせる。

    例: day1="2026-03-22T14:29:52", day2="2026-03-22T13:59:55"
     → day1="2026-03-21T13:59:55", day2="2026-03-22T13:59:55"

    これによりクライアントが「今日は day2 をクレーム済み、
    day3 は明日から」と正しく認識できる。
    """
    from datetime import timedelta
    result = []
    for entry in history:
        attended = entry.get("AttendedDay", {})
        if len(attended) <= 1:
            result.append(entry)
            continue
        try:
            sorted_keys = sorted(attended.keys(), key=lambda k: int(k), reverse=True)
            latest_ts = attended[sorted_keys[0]]
            latest_dt = datetime.fromisoformat(latest_ts)
        except (ValueError, TypeError, KeyError):
            result.append(entry)
            continue
        new_attended = {}
        for i, k in enumerate(sorted_keys):
            adjusted = latest_dt - timedelta(days=i)
            new_attended[k] = adjusted.strftime("%Y-%m-%dT%H:%M:%S")
        result.append({
            "AttendanceBookUniqueId": entry["AttendanceBookUniqueId"],
            "AttendedDay": new_attended,
        })
    return result


def make_account_db(server_id: int, nickname: str = "Sensei") -> dict:
    return {
        "ServerId": server_id,
        "PublisherAccountId": server_id,
        "Nickname": nickname,
        "CallName": nickname,
        "State": 4,
        "Level": 71,
        "Exp": 3465,
        "RepresentCharacterServerId": 1,
        "Comment": "",
        "GuildId": 0,
        "LastConnectDate": now_iso(),
        "CreateDate": now_iso(),
        "PlayerCharacterServerId": 0,
        "LobbyCharacterDBs": [],
        "AttachmentDBs": [],
    }


def make_currency_db(account_id: int) -> dict:
    # 公式ダンプ (1773921762958_res_proto1017.json) に基づく CurrencyDict / UpdateTimeDict
    # AccountLevel / AcademyLocationRankSum はロビーの通貨表示に必須
    currency_names = [
        "Gem", "GemPaid", "GemBonus", "Gold", "ActionPoint", "AcademyTicket",
        "ArenaTicket", "RaidTicket", "WeekDungeonChaserATicket", "WeekDungeonChaserBTicket",
        "WeekDungeonChaserCTicket", "SchoolDungeonATicket", "SchoolDungeonBTicket",
        "SchoolDungeonCTicket", "TimeAttackDungeonTicket", "MasterCoin",
        "WorldRaidTicketA", "WorldRaidTicketB", "WorldRaidTicketC",
        "ChaserTotalTicket", "SchoolDungeonTotalTicket",
        "EliminateTicketA", "EliminateTicketB", "EliminateTicketC", "EliminateTicketD",
        "CafeSummonTicket1", "CafeSummonTicket2"
    ]
    c_dict = {name: 0 for name in currency_names}
    c_dict["Gold"] = 1000000
    c_dict["Gem"] = 99999
    c_dict["GemBonus"] = 99999
    c_dict["ActionPoint"] = 0
    c_dict["AcademyTicket"] = 3
    c_dict["ChaserTotalTicket"] = 6
    c_dict["SchoolDungeonTotalTicket"] = 6
    c_dict["WeekDungeonChaserATicket"] = 3
    c_dict["WeekDungeonChaserBTicket"] = 3
    c_dict["WeekDungeonChaserCTicket"] = 3
    c_dict["SchoolDungeonATicket"] = 3
    c_dict["SchoolDungeonBTicket"] = 3
    c_dict["SchoolDungeonCTicket"] = 3
    c_dict["RaidTicket"] = 3

    # UpdateTimeDict に全通貨を含める (Gold/Gem/GemPaid/GemBonus も必要)
    update_names = [
        "Gold", "Gem", "GemPaid", "GemBonus",
        "ActionPoint", "AcademyTicket", "ArenaTicket", "RaidTicket",
        "WeekDungeonChaserATicket", "WeekDungeonChaserBTicket", "WeekDungeonChaserCTicket",
        "SchoolDungeonATicket", "SchoolDungeonBTicket", "SchoolDungeonCTicket",
        "TimeAttackDungeonTicket", "MasterCoin",
        "WorldRaidTicketA", "WorldRaidTicketB", "WorldRaidTicketC",
        "ChaserTotalTicket", "SchoolDungeonTotalTicket",
        "EliminateTicketA", "EliminateTicketB", "EliminateTicketC", "EliminateTicketD",
        "CafeSummonTicket1", "CafeSummonTicket2"
    ]
    t_dict = {name: now_iso() for name in update_names}

    return {
        "AccountServerId": account_id,
        "AccountLevel": 71,
        "AcademyLocationRankSum": 88,
        "CurrencyDict": c_dict,
        "UpdateTimeDict": t_dict,
    }


def make_character_db(account_id: int, unique_id: int, server_id: int, star_grade: int = 1) -> dict:
    return {
        "AccountServerId": account_id,
        "ServerId": server_id,
        "UniqueId": unique_id,
        "StarGrade": star_grade,
        "Level": 1,
        "Exp": 0,
        "FavorRank": 100,
        "FavorExp": 0,
        "PublicSkillLevel": 1,
        "ExSkillLevel": 1,
        "PassiveSkillLevel": 1,
        "ExtraPassiveSkillLevel": 1,
        "LeaderSkillLevel": 1,
        "IsNew": True,
        "IsLocked": False,
        "IsFavorite": False,
        "EquipmentServerIds": [0, 0, 0],
        "PotentialStats": {"1": 0, "2": 0, "3": 0},
        "CostumeUniqueId": 0,
    }


def make_item_db(account_id: int, unique_id: int, server_id: int, stack_count: int = 0) -> dict:
    return {
        "Type": 4,
        "AccountServerId": account_id,
        "ServerId": server_id,
        "UniqueId": unique_id,
        "StackCount": stack_count,
        "IsLocked": False,
    }


def make_equipment_db(account_id: int, unique_id: int, server_id: int, tier: int = 1) -> dict:
    return {
        "AccountServerId": account_id,
        "ServerId": server_id,
        "UniqueId": unique_id,
        "StackCount": 1,
        "Level": 0,
        "Tier": tier,
        "BoundCharacterServerId": 0,
        "IsLocked": False,
        "IsNew": True,
    }


def make_echelon_db(account_id: int, echelon_type: int = 1) -> dict:
    return {
        "AccountServerId": account_id,
        "EchelonType": echelon_type,
        "EchelonNumber": 1,
        "LeaderServerId": 0,
        "MainSlotServerIds": [0, 0, 0, 0],
        "SupportSlotServerIds": [0, 0],
        "SkillCardMulliganCharacterIds": [],
        "CombatStyleIndex": [0, 0, 0, 0, 0, 0], # 6個 (Int32[])
    }


def make_cafe_db(account_id: int, cafe_id: int = 1, cafe_server_id: int = 1) -> dict:
    return {
        "AccountId": account_id,
        "CafeDBId": cafe_server_id,
        "CafeId": cafe_id,
        "CafeRank": 10,
        "LastUpdate": now_iso(),
        "LastSummonDate": "0001-01-01T00:00:00",
        "IsNew": False,
        "ProductionAppliedTime": now_iso(),
        "ProductionDB": None,
        "CafeVisitCharacterDBs": {},
        "FurnitureDBs": [],
    }


def make_mail_db(account_id: int, mail_id: int, sender: str = "Server", comment: str = "Welcome!") -> dict:
    return {
        "AccountServerId": account_id,
        "MailServerId": mail_id,
        "UniqueId": 0,
        "Type": "System",
        "Sender": sender,
        "Comment": comment,
        "SendDate": now_iso(),
        "ExpireDate": "2099-12-31T00:00:00",
        "ParcelInfos": [
            {
                "Key": {"Type": 2, "Id": 3},  # GemBonus (CurrencyTypes.GemBonus=3)
                "Amount": 1000,
                "Multiplier": {"rawValue": 10000},
                "Probability": {"rawValue": 10000},
            }
        ],
        "RemainParcelInfos": [],
        "IsReceived": False,
        "IsNew": True,
    }


def make_raid_lobby_db(account_id: int) -> dict:
    return {
        "AccountServerId": account_id,
        "SeasonId": 1,
        "Tier": 4,
        "Ranking": 1,
        "BestRankingPoint": 0,
        "TotalRankingPoint": 0,
        "PlayingRaidDB": None,
        "ParticipateCharacterServerIds": [],
        "ReceiveRewardIds": [],
        "ReceivedRankingRewardId": [],
        "ReceiveLimitedRewardIds": [],
        "PlayableHighestDifficulty": {},
        "SweepPointByRaidUniqueId": {},
        "ClearDifficulty": ["Lunatic"],
        "CanReceiveRankingReward": False,
        "SeasonStartDate": now_iso(),
        "SeasonEndDate": "2099-12-31T00:00:00",
        "SettlementEndDate": "2099-12-31T00:00:00",
        "NextSeasonId": 2,
        "NextSeasonStartDate": "2099-12-31T00:00:00",
        "NextSeasonEndDate": "2099-12-31T00:00:00",
        "NextSettlementEndDate": "2099-12-31T00:00:00",
        "RemainFailCompensation": {"0": True},
    }


def make_arena_player_info(account_id: int) -> dict:
    return {
        "AccountServerId": account_id,
        "CurrentSeasonId": 1,
        "PlayerRank": 1,
        "DailyRewardActiveTime": "9999-12-31T23:59:59",
    }
