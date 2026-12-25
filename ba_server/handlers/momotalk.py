"""
handlers/momotalk.py - MomoTalk系プロトコルのハンドラ群

Protocol IDs:
  33001  MomoTalk_MessageList
  33002  MomoTalk_Read
  33004  MomoTalk_FavorSchedule
"""

from models import now_ticks, now_iso
import db as database


def handle_message_list(req: dict, account_id: int) -> dict:
    """Protocol 33001 - MomoTalk_MessageList
    DB に保存済みの既読状態を返す。
    """
    outlines = database.get_momotalk_outlines(account_id)
    return {
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MomoTalkOutLineDBs": outlines,
    }


def handle_read(req: dict, account_id: int) -> dict:
    """Protocol 33002 - MomoTalk_Read
    メッセージを既読にし、OutLineDB + 選択肢リストを DB に保存して返す。
    """
    char_db_id = req.get("CharacterDBId", 0)
    msg_group_id = req.get("LastReadMessageGroupId", 0)
    chosen_id = req.get("ChosenMessageId")

    outline = {
        "CharacterDBId": char_db_id,
        "CharacterId": _char_db_to_unique_id(account_id, char_db_id),
        "LatestMessageGroupId": msg_group_id,
        "LastUpdateDate": now_iso(),
    }
    if chosen_id is not None:
        outline["ChosenMessageId"] = chosen_id

    database.upsert_momotalk_outline(account_id, char_db_id, outline)

    if chosen_id is not None:
        choice_data = {
            "CharacterDBId": char_db_id,
            "MessageGroupId": msg_group_id,
            "ChosenMessageId": chosen_id,
            "ChosenDate": now_iso(),
        }
        database.upsert_momotalk_choice(account_id, char_db_id, msg_group_id, choice_data)

    choices = database.get_momotalk_choices(account_id, char_db_id)

    return {
        "Protocol": 33002,
        "MomoTalkOutLineDB": outline,
        "MomoTalkChoiceDBs": choices,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def handle_favor_schedule(req: dict, account_id: int) -> dict:
    """Protocol 33004 - MomoTalk_FavorSchedule
    スケジュール報酬を受け取る。通貨を返す。
    """
    schedule_id = req.get("ScheduleId", 0)
    currency = database.get_currency(account_id)

    return {
        "Protocol": 33004,
        "ParcelResultDB": {
            "AccountCurrencyDB": currency,
            "DisplaySequence": [],
            "ParcelForMission": [],
        },
        "FavorScheduleRecords": {},
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def _char_db_to_unique_id(account_id: int, char_db_id: int) -> int:
    """ServerId から UniqueId を引く (キャッシュ不要な程度の頻度)"""
    try:
        chars = database.get_characters(account_id)
        for c in chars:
            if c.get("ServerId") == char_db_id:
                return c.get("UniqueId", 0)
    except Exception:
        pass
    return 0


HANDLERS = {
    33001: handle_message_list,
    33002: handle_read,
    33004: handle_favor_schedule,
}
