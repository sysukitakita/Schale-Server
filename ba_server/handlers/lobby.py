"""
handlers/lobby.py - 静的ロビー系コンテンツ (ミッション・アカデミー)
"""

from datetime import datetime
import db as database
from models import now_ticks, now_iso

# スケジュール完了状態 (日次リセット) — {account_id: {"date": "YYYYMMDD", "records": {zone_id_str: [record_ids]}}}
_academy_schedule_state: dict[int, dict] = {}

# 公式ダンプから抽出した全スケジュールゾーンID
_ACADEMY_ZONE_IDS = [
    1, 10, 11, 12, 13, 14, 15, 16,
    20, 21, 22, 23, 24, 25, 26,
    30, 31, 32, 33, 34, 35, 36, 37,
    40, 41, 42, 43, 44, 45, 46, 47,
    50, 51, 52, 53, 54, 55, 56, 57,
    60, 61, 62, 63, 64, 65, 66, 67,
    70, 71, 72, 73, 74, 75, 76, 77,
    80, 81, 82, 83, 84, 85, 86, 87,
    90, 91, 92, 93, 94, 95, 96, 97,
    100, 101, 102, 103, 104, 105, 106, 107,
    110, 111, 112, 113, 114, 115, 116, 117,
    120, 121, 122, 123, 124, 125, 126, 127,
]


def _build_zone_visit_characters(account_id: int) -> dict:
    """アカウントのキャラクターをゾーンに分散配置して返す。
    日次シード (account_id + 日付) で毎日変わるが同日は一定。
    """
    import random
    from datetime import datetime
    chars = database.get_characters(account_id)
    if not chars:
        return {"1": []}

    today = datetime.now().strftime("%Y%m%d")
    seed = hash(f"{account_id}_{today}") & 0x7FFFFFFF
    rng = random.Random(seed)

    shuffled = list(chars)
    rng.shuffle(shuffled)

    zone_map = {}
    idx = 0
    for zone_id in _ACADEMY_ZONE_IDS:
        if idx >= len(shuffled):
            break
        count = rng.randint(1, 3)
        entries = []
        for _ in range(min(count, len(shuffled) - idx)):
            ch = shuffled[idx]
            entry = {"UniqueId": ch["UniqueId"]}
            sid = ch.get("ServerId", 0)
            if sid:
                entry["ServerId"] = sid
            entries.append(entry)
            idx += 1
        zone_map[str(zone_id)] = entries

    return zone_map

# アカデミーロケーション (全エリア最大ランク)
_ACADEMY_LOCATIONS = [
    {"LocationId": 1,  "Rank": 11},
    {"LocationId": 7,  "Rank": 11},
    {"LocationId": 11, "Rank": 11},
    {"LocationId": 12, "Rank": 11},
    {"LocationId": 14, "Rank": 11},
    {"LocationId": 16, "Rank": 11},
    {"LocationId": 17, "Rank": 11},
    {"LocationId": 19, "Rank": 11},
]


def handle_mission(protocol_id: int, req: dict) -> dict:
    if protocol_id == 8000:
        return {
            "Protocol": 8000,
            "MissionHistoryUniqueIds": [],
            "ProgressDBs": [],
            "DailySuddenMissionInfo": None,
            "ServerTimeTicks": now_ticks(),
            "ServerNotification": 8,
        }
    elif protocol_id == 8006:
        return {
            "Protocol": 8006,
            "GuideMissionSeasonDBs": [
                {
                    "SeasonId": 3,
                    "LoginCount": 7,
                    "StartDate": "2024-11-09T07:17:41",
                    "LoginDate": now_iso(),
                    "IsComplete": True,
                    "IsFinalMissionComplete": True,
                },
                {
                    "SeasonId": 1000,
                    "LoginCount": 7,
                    "StartDate": "2024-11-09T07:17:41",
                    "LoginDate": now_iso(),
                    "IsComplete": True,
                    "IsFinalMissionComplete": True,
                },
            ],
            "MissionProgressDBs": [],
            "ServerTimeTicks": now_ticks(),
            "ServerNotification": 8,
        }
    elif protocol_id == 8001:
        return {
            "Protocol": 8001,
            "AddedHistoryDBs": [],
            "ParcelResultDB": {"AcquiredItems": [], "DisplaySequence": []},
            "ServerTimeTicks": now_ticks(),
        }
    elif protocol_id == 8002:
        return {
            "Protocol": 8002,
            "AddedHistoryDBs": [],
            "ParcelResultDB": {"AcquiredItems": [], "DisplaySequence": []},
            "ServerTimeTicks": now_ticks(),
        }
    return {"Protocol": protocol_id, "ServerTimeTicks": now_ticks()}


def _get_schedule_records(account_id: int) -> dict:
    """当日のスケジュール完了状態を取得 (日次リセット)"""
    today = datetime.now().strftime("%Y%m%d")
    state = _academy_schedule_state.get(account_id)
    if not state or state.get("date") != today:
        _academy_schedule_state[account_id] = {"date": today, "records": {}}
    return _academy_schedule_state[account_id]["records"]


def handle_academy(protocol_id: int, req: dict, account_id: int = 0) -> dict:
    if protocol_id == 24000:
        return {
            "Protocol": 24000,
            "AcademyDB": {
                "LastUpdate": now_iso(),
                "ZoneVisitCharacterDBs": _build_zone_visit_characters(account_id),
                "ZoneScheduleGroupRecords": _get_schedule_records(account_id),
            },
            "AcademyLocationDBs": _ACADEMY_LOCATIONS,
            "ServerTimeTicks": now_ticks(),
            "ServerNotification": 8,
        }
    elif protocol_id == 24001:
        zone_id = req.get("ZoneId", 1)
        zone_chars = _build_zone_visit_characters(account_id)

        # そのゾーンにいるキャラクターのフルデータを取得
        zone_entries = zone_chars.get(str(zone_id), [])
        all_chars_by_uid = {ch["UniqueId"]: ch for ch in database.get_characters(account_id)}
        zone_char_dbs = [
            all_chars_by_uid[e["UniqueId"]]
            for e in zone_entries
            if e.get("UniqueId") in all_chars_by_uid
        ]

        # チケットは消費しない (公式ダンプでもスケジュール前後で変化なし)
        currency = database.get_currency(account_id)

        # スケジュール完了状態を記録
        records = _get_schedule_records(account_id)
        records[str(zone_id)] = [zone_id * 100 + 1]

        # 公式ダンプ準拠のレスポンス構造
        return {
            "Protocol": 24001,
            "ParcelResultDB": {
                "AcademyLocationDBs": _ACADEMY_LOCATIONS,
                "AccountCurrencyDB": currency,
                "CharacterDBs": zone_char_dbs,
                "ItemDBs": {},
                "DisplaySequence": [],
                "ParcelForMission": [],
            },
            "AcademyDB": {
                "LastUpdate": now_iso(),
                "ZoneVisitCharacterDBs": zone_chars,
                "ZoneScheduleGroupRecords": records,
            },
            "ExtraRewards": [],
            "ServerTimeTicks": now_ticks(),
            "ServerNotification": 8,
            "MissionProgressDBs": [],
        }
    return {"Protocol": protocol_id, "ServerTimeTicks": now_ticks()}
