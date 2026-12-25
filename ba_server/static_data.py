"""
static_data.py - アカウント初期データのシード用モジュール。

このファイルはアカウント作成時の一度限りのDB初期投入にのみ使用する。
ランタイムのレスポンス生成はすべて db.py から動的に行われる。

アイテム・ステージデータは ExcelDB から抽出した JSON を読み込む。
"""

import copy
import json
import os
import sys
from models import now_iso

_DIR = os.path.dirname(os.path.abspath(__file__))
_DATA_DIR = os.path.join(_DIR, "data")
_ITEM_IDS_JSON = os.path.join(_DATA_DIR, "item_ids.json")
_CAMPAIGN_STAGES_JSON = os.path.join(_DATA_DIR, "campaign_stages.json")


# ─────────────────────────────────────────────
#  全リリース済みキャラクター UniqueId
#  (JP ExcelDB.db / 2026-03 版 FavorLevelRewardDBSchemaから抽出, 255体)
# ─────────────────────────────────────────────
ALL_PLAYABLE_CHARACTER_IDS: list[int] = [
    10000, 10001, 10002, 10003, 10004, 10005, 10006, 10007, 10008, 10009,
    10010, 10011, 10012, 10013, 10014, 10015, 10016, 10017, 10018, 10019,
    10020, 10021, 10022, 10023, 10024, 10025, 10026, 10027, 10028, 10029,
    10030, 10031, 10032, 10033, 10034, 10035, 10036, 10037, 10038, 10039,
    10040, 10041, 10042, 10043, 10044, 10045, 10046, 10047, 10048, 10049,
    10050, 10051, 10052, 10053, 10054, 10055, 10056, 10057, 10058, 10059,
    10060, 10061, 10062, 10063, 10064, 10065, 10066, 10067, 10068, 10069,
    10070, 10071, 10072, 10073, 10074, 10075, 10076, 10077, 10078, 10079,
    10080, 10081, 10082, 10083, 10084, 10085, 10086, 10087, 10088, 10089,
    10090, 10091, 10092, 10093, 10094, 10095, 10096, 10097, 10098,
    10100, 10101, 10102, 10103, 10104, 10105, 10106, 10107, 10108, 10109,
    10110, 10111, 10112, 10113, 10114, 10115, 10116, 10117, 10118, 10119,
    10120, 10121, 10122, 10123, 10124, 10125, 10126, 10127, 10128, 10129,
    10130, 10131, 10132, 10133, 10134, 10135, 10136, 10137, 10138,
    13000, 13001, 13002, 13003, 13004, 13005, 13006, 13007, 13008, 13009,
    13010, 13011, 13012, 13013, 13014,
    16000, 16001, 16002, 16003, 16004, 16005, 16006, 16007, 16008, 16009,
    16010, 16011, 16012, 16013, 16014, 16015, 16016, 16017, 16018, 16019,
    20000, 20001, 20002, 20003, 20004, 20005, 20006, 20007, 20008, 20009,
    20010, 20011, 20012, 20013, 20014, 20015, 20016, 20017, 20018, 20019,
    20020, 20021, 20022, 20023, 20024, 20025, 20026, 20027, 20028, 20029,
    20030, 20031, 20032, 20033, 20034, 20035, 20036, 20037, 20038, 20039,
    20040, 20041, 20042, 20043, 20044, 20045, 20046, 20047, 20048, 20049,
    20050, 20051, 20052, 20053, 20054, 20055, 20056,
    23000, 23001, 23002, 23003, 23004, 23005, 23006, 23007, 23008,
    26000, 26001, 26002, 26003, 26004, 26005, 26006, 26007, 26008, 26009,
    26010, 26011, 26012, 26013, 26014, 26015,
]


def dump_character_unique_ids() -> list[int]:
    return list(ALL_PLAYABLE_CHARACTER_IDS)


# ─────────────────────────────────────────────
#  キャラクター — ダンプ不要で生成
# ─────────────────────────────────────────────
_CHAR_TEMPLATE = {
    "Type": 1,
    "StarGrade": 5,
    "Level": 90,
    "Exp": 0,
    "FavorRank": 20,
    "FavorExp": 0,
    "PublicSkillLevel": 10,
    "ExSkillLevel": 5,
    "PassiveSkillLevel": 10,
    "ExtraPassiveSkillLevel": 10,
    "LeaderSkillLevel": 1,
    "IsNew": False,
    "IsLocked": False,
    "IsFavorite": False,
    "EquipmentServerIds": [0, 0, 0],
    "PotentialStats": {"1": 0, "2": 0, "3": 0},
    "CostumeUniqueId": 0,
}


def dump_characters() -> list:
    """全リリース済みキャラクターのデフォルト CharacterDB リストを返す。"""
    result = []
    for uid in ALL_PLAYABLE_CHARACTER_IDS:
        c = copy.copy(_CHAR_TEMPLATE)
        c["UniqueId"] = uid
        c["ServerId"] = uid
        result.append(c)
    return result


# ─────────────────────────────────────────────
#  アイテム — ExcelDB の item_ids.json から動的生成
# ─────────────────────────────────────────────
_DEFAULT_STACK_COUNT = 9999


def dump_items() -> list:
    """ExcelDB から抽出した全アイテムIDを StackCount=9999 でシードリストとして返す。"""
    if not os.path.isfile(_ITEM_IDS_JSON):
        print(f"[static_data] {_ITEM_IDS_JSON} が見つかりません", file=sys.stderr)
        return []
    with open(_ITEM_IDS_JSON, encoding="utf-8") as f:
        item_ids = json.load(f)
    return [
        {"Type": 4, "UniqueId": uid, "StackCount": _DEFAULT_STACK_COUNT}
        for uid in item_ids
    ]


# ─────────────────────────────────────────────
#  ステージ履歴 — ExcelDB の campaign_stages.json から動的生成
# ─────────────────────────────────────────────
def dump_stage_history() -> list:
    """ExcelDB から抽出した全キャンペーンステージを星3クリア済みで返す。"""
    if not os.path.isfile(_CAMPAIGN_STAGES_JSON):
        print(f"[static_data] {_CAMPAIGN_STAGES_JSON} が見つかりません", file=sys.stderr)
        return []
    with open(_CAMPAIGN_STAGES_JSON, encoding="utf-8") as f:
        stages = json.load(f)
    ts = now_iso()
    return [
        {
            "ChapterUniqueId": s["ChapterUniqueId"],
            "StageUniqueId": s["StageUniqueId"],
            "TacticClearCountWithRankSRecord": 1,
            "ClearTurnRecord": 1,
            "Star1Flag": True,
            "Star2Flag": True,
            "Star3Flag": True,
            "LastPlay": ts,
            "TodayPlayCount": 0,
            "FirstClearRewardReceive": ts,
            "StarRewardReceive": ts,
        }
        for s in stages
    ]


def dump_chapter_rewards() -> list:
    """キャンペーンステージから全チャプターのクリア報酬受取履歴を生成。"""
    if not os.path.isfile(_CAMPAIGN_STAGES_JSON):
        print(f"[static_data] {_CAMPAIGN_STAGES_JSON} が見つかりません", file=sys.stderr)
        return []
    with open(_CAMPAIGN_STAGES_JSON, encoding="utf-8") as f:
        stages = json.load(f)
    ts = now_iso()
    chapters = sorted({s["ChapterUniqueId"] for s in stages})
    return [
        {
            "ChapterUniqueId": cid,
            "RewardType": 1,
            "ReceiveDate": ts,
        }
        for cid in chapters
    ]
