"""handlers/mission.py - ミッション管理ハンドラ"""

from models import now_ticks
import db as database

PROTOCOL_MISSION_LIST           = 8000
PROTOCOL_MISSION_REWARD         = 8001
PROTOCOL_MISSION_MULTIPLE_REWARD = 8002
PROTOCOL_MISSION_GUIDE_REWARD   = 8003

def _resp_base():
    return {"ServerTimeTicks": now_ticks(), "MissionProgressDBs": [], "EventMissionProgressDBDict": {}}

def handle_mission_list(req: dict, account_id: int) -> dict:
    """Protocol 8000 - Mission_List"""
    r = _resp_base()
    r["MissionProgressDBs"] = []
    r["EventMissionProgressDBs"] = {}
    r["GuideMissionSeasonIds"] = []
    r["ProfitMissionProgressDBs"] = []
    return r

def handle_mission_reward(req: dict, account_id: int) -> dict:
    """Protocol 8001 - Mission_Reward"""
    currency = database.get_currency(account_id)
    r = _resp_base()
    r["ParcelResultDB"] = {
        "AccountCurrencyDB": currency,
        "ItemDBs": {},
        "CharacterDBs": {},
    }
    return r

HANDLERS = {
    PROTOCOL_MISSION_LIST:            handle_mission_list,
    PROTOCOL_MISSION_REWARD:          handle_mission_reward,
    PROTOCOL_MISSION_MULTIPLE_REWARD: handle_mission_reward,
    PROTOCOL_MISSION_GUIDE_REWARD:    handle_mission_reward,
    8004: handle_mission_reward,   # Mission_MultipleGuideReward
    8005: lambda req, aid: _resp_base(),   # Mission_Sync
    8006: lambda req, aid: {**_resp_base(), "GuideMissionSeasonDBs": []},
}
