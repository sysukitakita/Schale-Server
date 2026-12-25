"""handlers/story.py - ストーリーモード戦闘プロトコルハンドラ

ストーリーモードの戦闘フロー (キャンペーンの 6001-6008 に対応する 190xx 系):
  19009 Scenario_EnterMainStage    → SaveDataDB 作成・返却
  19010 Scenario_ConfirmMainStage  → ゲーム開始確認
  19013 Scenario_MapMove           → ユニット移動
  19014 Scenario_EndTurn           → ターン終了
  19015 Scenario_EnterTactic       → 戦闘開始
  19016 Scenario_TacticResult      → 戦闘結果 (最終戦でステージクリアをトリガー)
"""

from models import now_ticks, now_iso
import db as database

# account_id → SaveDataDB (ContentType=14, 進行中ストーリー戦闘)
_active_story_stages: dict[int, dict] = {}

_CONTENT_TYPE_STORY = 14

# ストーリー戦闘で使う汎用エネミーID/エシェロンID
_ENEMY_ENTITY_START = 10001
_ECHELON_ENTITY_ID  = 1


def _resp_base() -> dict:
    return {
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def _empty_parcel(account_db=None, currency_db=None) -> dict:
    result = {
        "AcquiredItems": [], "CharacterDBs": [], "ConsumedItems": [],
        "DisplaySequence": [], "EquipmentDBs": {}, "FurnitureDBs": {},
        "ItemDBs": {}, "ParcelForMission": [], "RemovedEquipmentIds": [],
        "RemovedItemIds": [], "WeaponDBs": [],
        "BaseAccountExp": 0, "AdditionalAccountExp": 0,
    }
    if account_db is not None:
        result["AccountDB"] = account_db
    if currency_db is not None:
        result["AccountCurrencyDB"] = currency_db
    return result


def _build_story_save_data(stage_id: int, account_id: int) -> dict:
    """ストーリー戦闘用 SaveDataDB を生成する。

    公式ダンプ (stage 102120) を参考に ContentType=14 の最小構成を作る。
    エネミーは 3 体 (最後の 1 体を Grade=3 Boss に設定) で汎用的に動作する。
    """
    e1 = _ENEMY_ENTITY_START
    e2 = _ENEMY_ENTITY_START + 1
    e3 = _ENEMY_ENTITY_START + 2  # Boss

    enemy_infos = {
        str(e1): {
            "EntityId": e1, "Id": 40100021201, "Grade": 0,
            "Location": {"x": -7, "y": 5, "z": 2}, "ActionCount": 1,
        },
        str(e2): {
            "EntityId": e2, "Id": 40100021202, "Grade": 0,
            "Location": {"x": -8, "y": 5, "z": 3}, "ActionCount": 1,
        },
        str(e3): {
            "EntityId": e3, "Id": 40100021203, "Grade": 3,  # Boss
            "Location": {"x": -4, "y": 2, "z": 2}, "ActionCount": 1,
        },
    }

    echelon_infos = {
        "1": {
            "EntityId": 1,
            "HpInfos": {},
            "DyingInfos": {},
            "ActionCountMax": 1, "ActionCount": 0,
            "Mobility": 1, "StrategySightRange": 1,
            "Id": 40100021201,
            "Location": {"x": -8, "y": 8, "z": 0},
            "IsPlayer": True, "IsFixedEchelon": True,
        },
        "2": {
            "EntityId": 2,
            "HpInfos": {},
            "DyingInfos": {},
            "ActionCountMax": 1, "ActionCount": 0,
            "Mobility": 1, "StrategySightRange": 1,
            "Id": 40100021203,
            "Location": {"x": -5, "y": 5, "z": 0},
            "IsPlayer": True, "IsFixedEchelon": True,
            "MovementOrder": 1,
        },
    }

    return {
        "ContentType": _CONTENT_TYPE_STORY,
        "CampaignState": 0,
        "CurrentTurn": 0,
        "LastEnemyEntityId": e3,
        "EnemyInfos": enemy_infos,
        "EchelonInfos": echelon_infos,
        "WithdrawInfos": {},
        "StrategyObjects": {},
        "StrategyObjectRewards": {},
        "StrategyObjectHistory": [],
        "ActivatedHexaEventsAndConditions": {"0": [0]},
        "HexaEventDelayedExecutions": {},
        "TileMapStates": {"0": {}},
        "DisplayInfos": [],
        "DeployedEchelonInfos": [],
        "AccountServerId": account_id,
        "CreateTime": now_iso(),
        "StageUniqueId": stage_id,
        "StageEntranceFee": [],
        "EnemyKillCountByUniqueId": {},
        "EnemyClearCount": 0,
        "TacticRankSCount": 0,
        "TacticClearTimeMscSum": 0,
    }


# ─────────────────────────────────────────────────────────────────────────────
#  プロトコルハンドラ
# ─────────────────────────────────────────────────────────────────────────────

def handle_scenario_enter_stage(req: dict, account_id: int) -> dict:
    """19009 - Scenario_EnterMainStage"""
    stage_id = req.get("StageUniqueId", 0)
    save_data = _build_story_save_data(stage_id, account_id)
    _active_story_stages[account_id] = save_data

    r = _resp_base()
    r["Protocol"] = 19009
    r["SaveDataDB"] = save_data
    return r


def handle_scenario_confirm_stage(req: dict, account_id: int) -> dict:
    """19010 - Scenario_ConfirmMainStage"""
    save_data = _active_story_stages.get(account_id)
    if save_data is None:
        stage_id = req.get("StageUniqueId", 0)
        save_data = _build_story_save_data(stage_id, account_id)
        _active_story_stages[account_id] = save_data

    save_data["CampaignState"] = 2   # PlayerPhase
    save_data["CurrentTurn"] = 1

    echelon_infos = save_data.get("EchelonInfos", {})
    for unit in echelon_infos.values():
        unit["ActionCount"] = 1

    deployed = [
        {
            "EntityId": u["EntityId"],
            "DyingInfos": {},
            "Id": u.get("Id", -1),
            "Location": u.get("Location"),
            "IsPlayer": True,
            "IsFixedEchelon": True,
        }
        for u in echelon_infos.values()
    ]
    save_data["DeployedEchelonInfos"] = deployed

    currency = database.get_currency(account_id)
    account_db = database.get_account(account_id)

    r = _resp_base()
    r["Protocol"] = 19010
    r["SaveDataDB"] = save_data
    r["ParcelResultDB"] = _empty_parcel(account_db, currency)
    return r


def handle_scenario_map_move(req: dict, account_id: int) -> dict:
    """19013 - Scenario_MapMove"""
    save_data = _active_story_stages.get(account_id)
    if save_data is None:
        r = _resp_base()
        r["Protocol"] = 19013
        return r

    echelon_entity_id = req.get("EchelonEntityId", 0)
    dest = req.get("DestPosition", {"x": 0, "y": 0, "z": 0})

    save_data["CampaignState"] = 2
    save_data.setdefault("DisplayInfos", []).append({
        "Type": 12,
        "EntityId": echelon_entity_id,
        "Location": dest,
    })

    r = _resp_base()
    r["Protocol"] = 19013
    r["SaveDataDB"] = save_data
    r["EchelonEntityId"] = echelon_entity_id
    return r


def handle_scenario_end_turn(req: dict, account_id: int) -> dict:
    """19014 - Scenario_EndTurn"""
    save_data = _active_story_stages.get(account_id)
    if save_data is None:
        r = _resp_base()
        r["Protocol"] = 19014
        return r

    state = save_data.get("CampaignState", 2)
    echelon_infos = save_data.get("EchelonInfos", {})
    enemy_infos   = save_data.get("EnemyInfos", {})

    if state == 2:  # PlayerPhase → EnemyPhase
        save_data["CampaignState"] = 5
        # MoveUnit DisplayInfo をエシェロン位置に反映
        for di in save_data.get("DisplayInfos", []):
            if di.get("Type") == 12:
                eid = str(di.get("EntityId", 0))
                loc = di.get("Location", {})
                if eid in echelon_infos:
                    echelon_infos[eid]["Location"] = {
                        "x": loc.get("x", 0), "y": loc.get("y", 0), "z": loc.get("z", 0),
                    }

    elif state == 5:  # EnemyPhase → PlayerPhase
        save_data["CampaignState"] = 2
        save_data["CurrentTurn"] = save_data.get("CurrentTurn", 1) + 1
        # MoveUnit DisplayInfo で位置確定
        for di in save_data.get("DisplayInfos", []):
            if di.get("Type") == 12:
                eid = str(di.get("EntityId", 0))
                loc = di.get("Location", {})
                new_loc = {"x": loc.get("x", 0), "y": loc.get("y", 0), "z": loc.get("z", 0)}
                if eid in echelon_infos:
                    echelon_infos[eid]["Location"] = new_loc
                elif eid in enemy_infos:
                    enemy_infos[eid]["Location"] = new_loc
        save_data["DisplayInfos"] = []
        for unit in echelon_infos.values():
            unit["ActionCount"] = unit.get("ActionCount", 0) + 1
        for unit in enemy_infos.values():
            unit["ActionCount"] = 1

    r = _resp_base()
    r["Protocol"] = 19014
    r["SaveDataDB"] = save_data
    return r


def handle_scenario_enter_tactic(req: dict, account_id: int) -> dict:
    """19015 - Scenario_EnterTactic"""
    save_data = _active_story_stages.get(account_id)
    if save_data:
        enemy_index = req.get("EnemyIndex")
        if enemy_index is not None:
            save_data["_battle_target_entity_id"] = int(enemy_index)

    r = _resp_base()
    r["Protocol"] = 19015
    return r


def handle_scenario_tactic_result(req: dict, account_id: int) -> dict:
    """19016 - Scenario_TacticResult

    戦闘結果を処理し、全敵撃破時に DisplayInfos[Type=1, StageRewardInfo] を
    付与してクライアントのステージクリア画面をトリガーする。
    その後クライアントは 19001 (Scenario_Clear) を呼ぶ。
    """
    save_data = _active_story_stages.get(account_id)

    summary = req.get("Summary", {})
    is_win = (summary.get("Winner") == "Group01") or (summary.get("EndType", 0) == 4)
    is_boss = summary.get("IsBossBattle", False)

    if save_data and is_win:
        enemy_infos   = save_data.get("EnemyInfos", {})
        echelon_infos = save_data.get("EchelonInfos", {})

        # ① 未反映の MoveUnit を位置に確定
        for di in save_data.get("DisplayInfos", []):
            if di.get("Type") == 12:
                eid = str(di.get("EntityId", 0))
                loc = di.get("Location", {})
                if eid in echelon_infos:
                    echelon_infos[eid]["Location"] = {
                        "x": loc.get("x", 0), "y": loc.get("y", 0), "z": loc.get("z", 0),
                    }
        save_data["DisplayInfos"] = []

        # ② 倒した敵を 1 体削除 (エンティティID はダミーなので先頭から削除)
        save_data.pop("_battle_target_entity_id", None)
        if enemy_infos:
            first_key = next(iter(enemy_infos))
            enemy_infos.pop(first_key, None)

        # ③ ActionCount を 0 に
        for unit in echelon_infos.values():
            if unit.get("IsPlayer"):
                unit["ActionCount"] = 0

        save_data["EnemyClearCount"] = save_data.get("EnemyClearCount", 0) + 1

        # ④ IsBossBattle=True (クライアントが最終戦と報告) or 全敵撃破でステージクリア
        if is_boss or not enemy_infos:
            save_data.pop("EnemyInfos", None)  # キーを完全削除
            save_data["CampaignState"] = 5  # EnemyPhase のまま (官製ダンプ準拠)

            # CampaignStageHistoryDB を構築
            stage_id = save_data.get("StageUniqueId", 0)
            now = now_iso()
            history_entry = {
                "StoryUniqueId": -1,
                "ChapterUniqueId": -1,
                "StageUniqueId": stage_id,
                "LastPlay": now,
                "FirstClearRewardReceive": now,
            }

            # DisplayInfos[Type=1] でクライアントのクリア画面をトリガー
            save_data["DisplayInfos"] = [
                {
                    "Type": 1,
                    "Parameter": 1,
                    "StageRewardInfo": {
                        "FirstClearReward": [],
                        "ThreeStarReward": [],
                        "StrategyObjectRewards": {},
                        "ParcelResultDB": {},
                        "EventContentBonusReward": [],
                        "CampaignStageHistoryDB": history_entry,
                    },
                }
            ]
            # アクティブステージを解除
            _active_story_stages.pop(account_id, None)

    r = _resp_base()
    r["Protocol"] = 19016
    r["IsPlayerWin"] = is_win
    if save_data:
        r["SaveDataDB"] = save_data
    return r
