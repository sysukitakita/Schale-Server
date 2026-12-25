"""handlers/campaign.py - キャンペーン/ステージ系ハンドラ

集中指揮 (Concentrate Campaign) のプロトコルフロー:
  6001 EnterMainStage   → SaveDataDB 作成・返却
  6003 DeployEchelon    → 部隊配置、SaveDataDB 更新して返却
  6002 ConfirmMainStage → ゲーム開始確認、SaveDataDB + ParcelResultDB + StageInfo
  6005 MapMove          → ユニット移動、SaveDataDB 更新
  6007 EnterTactic      → 戦闘開始
  6008 TacticResult     → 戦闘結果
  6006 EndTurn          → ターン終了
"""

from models import now_ticks, now_iso
import db as database
from hex_maps import get_stage_map
from unit_excel import get as get_unit_excel

# ── ステージ進行状態の保持 ──────────────────────────────────────
# account_id → SaveDataDB (現在進行中のステージ)
_active_stages: dict[int, dict] = {}


def _resp_base():
    return {"ServerTimeTicks": now_ticks(), "MissionProgressDBs": [], "EventMissionProgressDBDict": {}}


def _get_active_save(account_id: int) -> dict | None:
    return _active_stages.get(account_id)


def _set_active_save(account_id: int, save_data: dict):
    _active_stages[account_id] = save_data


def _ensure_active_save(account_id: int, req: dict) -> dict:
    """アクティブなステージ状態を保証する。無ければ再構築。"""
    save_data = _get_active_save(account_id)
    if save_data is not None:
        return save_data
    stage_id = req.get("StageUniqueId", 1011101)
    handle_enter_stage({"StageUniqueId": stage_id}, account_id)
    return _get_active_save(account_id)


# ── プロトコルハンドラ ─────────────────────────────────────────

def handle_campaign_list(req: dict, account_id: int) -> dict:
    """Protocol 6000 - Campaign_List"""
    r = _resp_base()
    r["StageHistoryDBs"] = database.get_stage_history(account_id)
    r["CampaignChapterClearRewardHistoryDBs"] = database.get_chapter_clear_rewards(account_id)
    r["StrategyObjecthistoryDBs"] = []
    r["EventContentCarryoverStageSaveDBs"] = []
    return r


def handle_enter_stage(req: dict, account_id: int) -> dict:
    """Protocol 6001 - Campaign_EnterMainStage

    公式レスポンスに準拠した SaveDataDB を返す。
    hex_maps モジュールからステージ別の敵配置・タイル情報を取得する。
    """
    r = _resp_base()
    stage_id = req.get("StageUniqueId", 1011101)
    stage_map = get_stage_map(stage_id)

    _BP = lambda v: {"rawValue": v}
    save_data = {
        "ContentType": 1,
        "CampaignState": 0,
        "CurrentTurn": 0,
        "LastEnemyEntityId": stage_map["LastEnemyEntityId"],
        "EnemyInfos": stage_map["EnemyInfos"],
        "EchelonInfos": {},
        "WithdrawInfos": {},
        "StrategyObjects": stage_map["StrategyObjects"],
        "StrategyObjectRewards": {},
        "StrategyObjectHistory": [],
        "ActivatedHexaEventsAndConditions": {"0": [0]},
        "HexaEventDelayedExecutions": {},
        "TileMapStates": stage_map["TileMapStates"],
        "DisplayInfos": [],
        "DeployedEchelonInfos": [],
        "AccountServerId": account_id,
        "CreateTime": now_iso(),
        "StageUniqueId": stage_id,
        "StageEntranceFee": [
            {"Key": {"Type": 2, "Id": 5}, "Amount": 10,
             "Multiplier": _BP(10000), "Probability": _BP(10000)},
        ],
        "EnemyKillCountByUniqueId": {},
        "EnemyClearCount": 0,
        "TacticRankSCount": 0,
        "TacticClearTimeMscSum": 0,
    }

    _set_active_save(account_id, save_data)

    r["SaveDataDB"] = save_data
    r["ServerNotification"] = 8
    return r


def _empty_parcel_result(account_db=None, currency_db=None) -> dict:
    """Shittim-Server の ParcelResultDB 型に準拠した空のパーセル結果。

    Shittim-Server の ConfirmMainStage ハンドラが明示的に設定するフィールドのみ含める。
    Dictionary 型フィールドは {} (object)、List 型フィールドは [] (array) で返す。
    """
    result = {
        "AcademyLocationDBs": [],
        "AcquiredItems": [],
        "CharacterDBs": [],
        "CharacterNewUniqueIds": [],
        "ConsumedItems": [],
        "CostumeDBs": [],
        "DisplaySequence": [],
        "EmblemDBs": [],
        "EquipmentDBs": {},           # Dictionary<long, EquipmentDB>
        "FurnitureDBs": {},            # Dictionary<long, FurnitureDB>
        "GachaResultCharacters": [],
        "IdCardBackgroundDBs": {},     # Dictionary<long, IdCardBackgroundDB>
        "ItemDBs": {},                 # Dictionary<long, ItemDB>
        "MemoryLobbyDBs": [],
        "ParcelForMission": [],
        "ParcelResultStepInfoList": [],
        "RemovedEquipmentIds": [],
        "RemovedFurnitureIds": [],
        "RemovedItemIds": [],
        "SecretStoneCharacterIdAndCounts": {},  # Dictionary<long, int>
        "StickerDBs": [],
        "TSSCharacterDBs": [],
        "WeaponDBs": [],
        "BaseAccountExp": 0,
        "AdditionalAccountExp": 0,
        "NewbieBoostAccountExp": 0,
    }
    # AccountDB / AccountCurrencyDB は非nullの場合のみ含める
    # (Shittim-Server は NullValueHandling.Ignore で null を省略)
    if account_db is not None:
        result["AccountDB"] = account_db
    if currency_db is not None:
        result["AccountCurrencyDB"] = currency_db
    return result


def _get_echelon_hp_infos(account_id: int) -> dict:
    """保存済みエシュロンからキャラServerIDを取得し、HpInfos を構築。

    Shittim-Server の CreateHpInfos と同等:
      MainSlotServerIds + SupportSlotServerIds の各IDを 10000 (満タン) にマップ。
    """
    echelons = database.get_echelons(account_id)
    hp = {}
    # EchelonType=1 (Attack) の最初のエシュロンを使う
    for ech in echelons:
        if ech.get("EchelonType") == 1:
            for sid in ech.get("MainSlotServerIds", []):
                if sid and sid > 0:
                    hp[str(sid)] = 10000
            for sid in ech.get("SupportSlotServerIds", []):
                if sid and sid > 0:
                    hp[str(sid)] = 10000
            if hp:
                break
    return hp


def handle_deploy_echelon(req: dict, account_id: int) -> dict:
    """Protocol 6003 - Campaign_DeployEchelon

    クライアントから部隊配置情報を受け取り、SaveDataDB の EchelonInfos を更新。
    Shittim-Server の DeployConcentratedEchelon と同等の処理。
    """
    r = _resp_base()
    save_data = _ensure_active_save(account_id, req)
    echelon_infos = save_data.get("EchelonInfos", {})

    # クライアントが送信する DeployedEchelons: [{EntityId, Id, Location, ...}, ...]
    deployed = req.get("DeployedEchelons", [])

    # 再配置: まず送信された EntityId を除去
    for unit in deployed:
        echelon_infos.pop(str(unit.get("EntityId", 0)), None)

    movement_order = len(echelon_infos)

    # エシュロンのキャラ情報から HpInfos を構築
    hp_infos = _get_echelon_hp_infos(account_id)

    for unit in deployed:
        entity_id = unit.get("EntityId", 0)
        if entity_id == 0:
            continue

        movement_order += 1
        echelon_infos[str(entity_id)] = {
            "EntityId": entity_id,
            "HpInfos": hp_infos,
            "DyingInfos": {},
            "BuffInfos": {},
            "ActionCountMax": 1,
            "ActionCount": 0,
            "Mobility": 1,
            "StrategySightRange": 1,
            "Id": unit.get("Id", -1),
            "Location": unit.get("Location", {"x": 0, "y": 0, "z": 0}),
            "Rotate": unit.get("Rotate"),
            "IsPlayer": True,
            "IsFixedEchelon": unit.get("IsFixedEchelon", False),
            "MovementOrder": movement_order,
        }

    save_data["EchelonInfos"] = echelon_infos
    _set_active_save(account_id, save_data)

    r["SaveDataDB"] = save_data
    return r


def handle_withdraw_echelon(req: dict, account_id: int) -> dict:
    """Protocol 6004 - Campaign_WithdrawEchelon

    配置済みエシュロンを撤退させる。
    """
    r = _resp_base()
    save_data = _ensure_active_save(account_id, req)

    withdraw_ids = req.get("WithdrawEchelonEntityId", [])
    echelon_infos = save_data.get("EchelonInfos", {})

    # 撤退するエシュロンのDB情報を構築
    withdraw_echelon_dbs = []
    for eid in withdraw_ids:
        echelon_infos.pop(str(eid), None)
        withdraw_echelon_dbs.append({
            "AccountServerId": account_id,
            "EchelonType": 1,
            "EchelonNumber": eid,
            "ExtensionType": 0,
            "LeaderServerId": 0,
            "MainSlotServerIds": [0, 0, 0, 0],
            "SupportSlotServerIds": [0, 0],
            "TSSInteractionServerId": 0,
            "UsingFlag": 0,
            "SkillCardMulliganCharacterIds": [],
            "CombatStyleIndex": [0, 0, 0, 0, 0, 0],
        })

    save_data["EchelonInfos"] = echelon_infos
    _set_active_save(account_id, save_data)

    r["SaveDataDB"] = save_data
    r["WithdrawEchelonDBs"] = withdraw_echelon_dbs
    return r


def handle_confirm_stage(req: dict, account_id: int) -> dict:
    """Protocol 6002 - Campaign_ConfirmMainStage

    ゲーム開始を確認。CampaignState を PlayerPhase にし、
    ParcelResultDB と StageInfo を返す。
    """
    r = _resp_base()

    save_data = _ensure_active_save(account_id, req)

    # ゲーム開始: PlayerPhase に遷移
    # CampaignState enum: BeforeStart=0, BeginPlayerPhase=1, PlayerPhase=2
    save_data["CampaignState"] = 2  # PlayerPhase
    save_data["CurrentTurn"] = 1

    # DeployedEchelonInfos をセット
    echelon_infos = save_data.get("EchelonInfos", {})
    deployed_list = []
    for unit in echelon_infos.values():
        deployed_list.append({
            "EntityId": unit["EntityId"],
            "DyingInfos": {},
            "Id": unit.get("Id", 0),
            "Location": unit.get("Location"),
            "IsPlayer": True,
        })
    save_data["DeployedEchelonInfos"] = deployed_list

    # ActionCount を 1 にリセット
    for unit in echelon_infos.values():
        unit["ActionCount"] = 1

    save_data["ActivatedHexaEventsAndConditions"] = {"0": [0]}
    _set_active_save(account_id, save_data)

    currency = database.get_currency(account_id)
    stage_id = save_data.get("StageUniqueId", 1011101)

    account_db = database.get_account(account_id)

    r["SaveDataDB"] = save_data
    r["ParcelResultDB"] = _empty_parcel_result(account_db, currency)
    r["StageInfo"] = _build_stage_info(stage_id)
    r["ServerNotification"] = 8
    return r


def _build_stage_info(stage_id: int) -> dict:
    """ConfirmMainStage に必要な StageInfo を構築。

    Shittim-Server の GetStageInfo と同等のフィールドを設定。
    Shittim-Server は NullValueHandling.Ignore で null フィールドを省略するが、
    Python 側では明示的に None を除外して返す。
    """
    area_id = stage_id // 1000000
    chapter_num = (stage_id // 10000) % 100
    chapter_unique_id = area_id * 1000 + chapter_num

    info = {
        "UniqueId": stage_id,
        "DevName": f"Stage_{stage_id}",
        "ChapterNumber": area_id,
        "StageNumber": str(stage_id % 10),
        "TutorialStageNumber": 0,
        "RecommandLevel": 1,
        "StrategyMap": f"strategymap_{stage_id}",
        "BackgroundBG": "",
        "StoryUniqueId": chapter_unique_id,
        "ChapterUniqueId": chapter_unique_id,
        "DailyPlayCountLimit": 0,
        "StageTopography": 0,
        "StageEnterCostAmount": 10,
        "MaxTurn": 100,
        "MaxEchelonCount": 2,
        "StageDifficulty": 1,  # Normal
        "DailyPlayLimit": 0,
        "PlayTimeLimit": "00:00:00",
        "PlayTurnLimit": 0,
        "StarConditionTurnCount": 0,
        "StarConditionSTacticRackCount": 0,
        "RewardUniqueId": 0,
        "TacticRewardPlayerExp": 0,
        "TacticRewardExp": 10,
        "ShowClearDeckButton": False,
        "StrategyEnvironment": 0,
        "ContentType": 1,  # CampaignMainStage
        "GroundId": 0,
        "StrategySkipGroundId": 0,
        "BattleDuration": 120,
        "BGMId": 0,
        "FixedEchelonId": 0,
        "IsEventContent": False,
        "IsDeprecated": False,
        "EchelonExtensionType": 0,
    }
    # Shittim-Server は null フィールドを省略するため、
    # nullable フィールド (PrerequisiteScenarioIds, StageReward 等) は含めない
    return info


def handle_map_move(req: dict, account_id: int) -> dict:
    """Protocol 6005 - Campaign_MapMove

    - CampaignState = PlayerPhase を維持
    - DisplayInfos に MoveUnit を追加 (クライアントのアニメーション・戦闘検出用)
    - Location 確定は EndTurn(PlayerPhase→EnemyPhase) で行う
    - EchelonEntityId はレスポンスに含めない
    """
    r = _resp_base()

    save_data = _ensure_active_save(account_id, req)

    echelon_entity_id = req.get("EchelonEntityId", 0)
    dest = req.get("DestPosition", {"x": 0, "y": 0, "z": 0})

    save_data["CampaignState"] = 2  # PlayerPhase

    if save_data.get("DisplayInfos") is None:
        save_data["DisplayInfos"] = []
    save_data["DisplayInfos"].append({
        "Type": 12,  # HexaDisplayType.MoveUnit
        "EntityId": echelon_entity_id,
        "Location": dest,
    })

    _set_active_save(account_id, save_data)

    r["SaveDataDB"] = save_data
    return r


def _hex_distance(ax, ay, bx, by) -> int:
    """ヘックスグリッド (cube 座標) 上の2点間距離。"""
    az, bz = -(ax + ay), -(bx + by)
    return max(abs(ax - bx), abs(ay - by), abs(az - bz))


def _process_enemy_ai(save_data: dict):
    """敵AIターン: Pursuit タイプの敵をプレイヤーに向かって1マス移動させる。

    移動先を DisplayInfos (Type=12 MoveUnit) に追加する。
    EnemyInfos の Location は EndTurn(EnemyPhase→PlayerPhase) で反映される。

    AIMoveType:
      None  : 移動しない
      Guard : 移動しない (守備位置維持)
      Pursuit: 最も近いプレイヤーエシュロンへ1マス移動
    """
    enemy_infos   = save_data.get("EnemyInfos", {})
    echelon_infos = save_data.get("EchelonInfos", {})
    display_infos = save_data.setdefault("DisplayInfos", [])

    # プレイヤーが存在しない場合はスキップ
    player_locs = [
        (u["Location"]["x"], u["Location"]["y"])
        for u in echelon_infos.values()
        if u.get("IsPlayer") and "Location" in u
    ]
    if not player_locs:
        return

    # 占有タイルのセット (敵同士・プレイヤーとの重複を防ぐ)
    occupied: set[tuple[int, int]] = set()
    for u in echelon_infos.values():
        loc = u.get("Location", {})
        occupied.add((loc.get("x", 0), loc.get("y", 0)))
    for u in enemy_infos.values():
        loc = u.get("Location", {})
        occupied.add((loc.get("x", 0), loc.get("y", 0)))

    # ヘックスの6方向 (cube 座標の隣接タイル)
    HEX_DIRS = [(1,-1), (-1,1), (1,0), (-1,0), (0,1), (0,-1)]

    for eid, enemy in enemy_infos.items():
        excl     = get_unit_excel(enemy.get("Id", 0))
        ai_type  = excl.get("AIMoveType", "None")
        mobility = enemy.get("Mobility", 0)

        if ai_type != "Pursuit" or mobility <= 0:
            continue  # Guard/None は移動しない

        cx = enemy["Location"]["x"]
        cy = enemy["Location"]["y"]

        # 最も近いプレイヤーを探す
        nearest_px, nearest_py = min(
            player_locs, key=lambda p: _hex_distance(cx, cy, p[0], p[1])
        )
        dist = _hex_distance(cx, cy, nearest_px, nearest_py)
        if dist <= 1:
            continue  # 既に隣接済み → 移動不要

        # 6方向の隣接タイルから最もターゲットに近いタイルを選ぶ
        best_tile = None
        best_dist = dist  # 現在距離より縮まらなければ動かない
        for dx, dy in HEX_DIRS:
            nx, ny = cx + dx, cy + dy
            if (nx, ny) in occupied:
                continue
            d = _hex_distance(nx, ny, nearest_px, nearest_py)
            if d < best_dist:
                best_dist = d
                best_tile = (nx, ny)

        if best_tile is None:
            continue

        nx, ny = best_tile
        display_infos.append({
            "Type":     12,           # HexaDisplayType.MoveUnit
            "EntityId": int(eid),
            "Location": {"x": nx, "y": ny, "z": -(nx + ny)},
        })
        # 占有セットを更新 (複数敵が同タイルに移動しないよう)
        occupied.discard((cx, cy))
        occupied.add((nx, ny))


def handle_end_turn(req: dict, account_id: int) -> dict:
    """Protocol 6006 - Campaign_EndTurn

    PlayerPhase → EnemyPhase:
      - 敵AI移動を計算して DisplayInfos に追加
    EnemyPhase → PlayerPhase:
      - DisplayInfos の MoveUnit でプレイヤー・敵の位置を確定
      - ActionCount++, CurrentTurn++
    """
    r = _resp_base()

    # _ensure_active_save ではなく _get_active_save を使う:
    # アクティブステージがなければ再構築しない (全敵撃破後に敵が復活するバグ防止)
    save_data = _get_active_save(account_id)
    if save_data is None:
        return r

    state         = save_data.get("CampaignState", 2)
    echelon_infos = save_data.get("EchelonInfos", {})
    enemy_infos   = save_data.get("EnemyInfos", {})

    if state == 2:  # PlayerPhase → EnemyPhase
        save_data["CampaignState"] = 5

        # DisplayInfos の MoveUnit を EchelonInfos.Location に確定する
        # ここで確定することで「敵フェーズ開始時に初期地点へテレポート」を防ぐ
        # DisplayInfos 自体は残す:
        #   - クライアントがこのレスポンスを受け取って移動アニメーションを再生する
        #   - プレイヤーが敵タイルに到達したことをクライアントが検出して戦闘を開始する
        for di in save_data.get("DisplayInfos", []):
            if di.get("Type") == 12:  # HexaDisplayType.MoveUnit
                eid = str(di.get("EntityId", 0))
                loc = di.get("Location", {})
                if eid in echelon_infos:
                    echelon_infos[eid]["Location"] = {
                        "x": loc.get("x", 0),
                        "y": loc.get("y", 0),
                        "z": loc.get("z", 0),
                    }

        # 敵AIの移動を計算して DisplayInfos に追加
        _process_enemy_ai(save_data)

    elif state == 5:  # EnemyPhase → PlayerPhase
        save_data["CampaignState"] = 2
        save_data["CurrentTurn"]   = save_data.get("CurrentTurn", 1) + 1

        # DisplayInfos の MoveUnit からプレイヤー・敵の位置を確定
        for di in save_data.get("DisplayInfos", []):
            if di.get("Type") != 12:  # HexaDisplayType.MoveUnit
                continue
            eid = str(di.get("EntityId", 0))
            loc = di.get("Location", {})
            new_loc = {"x": loc.get("x", 0), "y": loc.get("y", 0), "z": loc.get("z", 0)}
            if eid in echelon_infos:
                echelon_infos[eid]["Location"] = new_loc
            elif eid in enemy_infos:
                enemy_infos[eid]["Location"] = new_loc

        # DisplayInfos をクリア (新ターンは白紙から)
        save_data["DisplayInfos"] = []

        # プレイヤーの ActionCount +1、敵は ActionCount を 1 に戻す
        for unit in echelon_infos.values():
            unit["ActionCount"] = unit.get("ActionCount", 0) + 1
        for unit in enemy_infos.values():
            unit["ActionCount"] = 1

    _set_active_save(account_id, save_data)

    r["SaveDataDB"] = save_data
    return r


def handle_enter_tactic(req: dict, account_id: int) -> dict:
    """Protocol 6007 - Campaign_EnterTactic

    EnemyIndex (攻撃対象の敵 EntityId) を save_data に一時保存する。
    TacticResult で勝利した際にその敵を EnemyInfos から削除するために使用。
    """
    save_data = _get_active_save(account_id)
    if save_data:
        # EnemyIndex が 0 の場合 (最初の敵) も確実に保存するため None チェックを使用
        enemy_index = req.get("EnemyIndex")
        if enemy_index is not None:
            save_data["_battle_target_entity_id"] = int(enemy_index)
    return _resp_base()


def handle_enter_strategy_skip(req: dict, account_id: int) -> dict:
    """Protocol 6020 - Campaign_EnterMainStageStrategySkip

    IsTacticSkip=True の敵に対してクライアントが呼ぶ。EnterTactic と同等。
    EnemyIndex を保存するだけでステージ状態はリセットしない。
    """
    save_data = _get_active_save(account_id)
    if save_data:
        enemy_index = req.get("EnemyIndex")
        if enemy_index is not None:
            save_data["_battle_target_entity_id"] = int(enemy_index)
    return _resp_base()


def _calc_tactic_rank(summary: dict) -> int:
    """BattleSummary からタクティックランクを計算。

    Blue Archive のランク判定:
    - S (3): 全敵撃破 + 時間内 + 味方生存
    - A (2): 全敵撃破 + 時間内
    - B (1): 全敵撃破
    - C (0): クリア (デフォルト)

    ランク値: C=0, B=1, A=2, S=3
    """
    end_type = summary.get("EndType", 0)
    is_abort = summary.get("IsAbort", False)

    # 中断または非クリアはCランク
    if is_abort or end_type != 1:  # BattleEndType.Clear = 1
        return 0

    # Group02Summary (敵) のデータから全敵撃破を判定
    group02 = summary.get("Group02Summary", {})
    enemy_heroes = group02.get("Heroes", [])
    all_enemies_dead = all(
        h.get("DeadFrame", -1) != -1 for h in enemy_heroes
    ) if enemy_heroes else True

    if not all_enemies_dead:
        return 0  # C ランク

    # Group01Summary (味方) のデータから生存判定
    group01 = summary.get("Group01Summary", {})
    player_heroes = group01.get("Heroes", [])
    all_alive = all(
        h.get("DeadFrame", -1) == -1 for h in player_heroes
    ) if player_heroes else True

    # クリア時間判定 (EndFrame / 30fps = 秒)
    end_frame = summary.get("EndFrame", 0)
    clear_time_sec = end_frame / 30.0 if end_frame > 0 else 999

    # S ランク: 全敵撃破 + 120秒以内 + 味方全員生存
    if all_enemies_dead and clear_time_sec <= 120 and all_alive:
        return 3  # S
    # A ランク: 全敵撃破 + 120秒以内
    if all_enemies_dead and clear_time_sec <= 120:
        return 2  # A
    # B ランク: 全敵撃破
    if all_enemies_dead:
        return 1  # B

    return 0  # C


def handle_tactic_result(req: dict, account_id: int) -> dict:
    """Protocol 6008 / 6021 - Campaign_TacticResult / StrategySkipResult

    Shittim-Server の TacticResult と同等の処理:
    - BattleSummary からランク計算
    - SaveDataDB の DisplayInfos をクリア、ActionCount = 0
    - TacticRankSCount を更新
    - CampaignStageHistoryDB を保存・返却
    """
    currency = database.get_currency(account_id)

    # BattleSummary からステージ情報を取得
    summary = req.get("Summary", {})
    stage_id = summary.get("StageId", req.get("StageUniqueId", 1011101))

    area_id = stage_id // 1000000
    chapter_num = (stage_id // 10000) % 100
    chapter_id = area_id * 1000 + chapter_num

    # ランク計算
    # スキップ戦闘 (SkipSummary あり) は Summary が空なので個別処理
    is_skip_battle = "SkipSummary" in req
    tactic_rank = 3 if is_skip_battle else _calc_tactic_rank(summary)  # スキップ=自動勝利=Sランク

    # スター条件判定
    group02 = summary.get("Group02Summary", {})
    enemy_heroes = group02.get("Heroes", [])
    all_dead = all(h.get("DeadFrame", -1) != -1 for h in enemy_heroes) if enemy_heroes else True
    end_frame = summary.get("EndFrame", 0)
    clear_time = end_frame / 30.0 if end_frame > 0 else 999
    group01 = summary.get("Group01Summary", {})
    player_heroes = group01.get("Heroes", [])
    all_alive = all(h.get("DeadFrame", -1) == -1 for h in player_heroes) if player_heroes else True

    star1 = all_dead                          # 全敵撃破
    star2 = all_dead and clear_time <= 120    # 120秒以内に全敵撃破
    star3 = all_alive                         # 味方全員生存

    now = now_iso()
    stage_data = {
        "ChapterUniqueId": chapter_id,
        "StageUniqueId": stage_id,
        "TacticClearCountWithRankSRecord": 1 if tactic_rank >= 3 else 0,
        "ClearTurnRecord": 1,
        "Star1Flag": star1,
        "Star2Flag": star2,
        "Star3Flag": star3,
        "LastPlay": now,
        "TodayPlayCount": 1,
        "FirstClearRewardReceive": now,
        "StarRewardReceive": now,
    }
    database.upsert_stage_history(account_id, stage_id, stage_data)
    saved_stage = database.get_stage_history(account_id)
    history_entry = next((s for s in saved_stage if s["StageUniqueId"] == stage_id), stage_data)

    # SaveDataDB を更新
    save_data = _get_active_save(account_id)
    # IsTacticSkip=True の敵 (79%) は EnterTactic を経ずに StrategySkipResult (6021) を
    # 直接呼ぶため Summary が空。SkipSummary が存在すれば自動勝利と判定する。
    normal_win = (summary.get("EndType", 0) == 1 and not summary.get("IsAbort", False))
    is_win     = normal_win or is_skip_battle
    if save_data:
        echelon_infos = save_data.get("EchelonInfos", {})
        enemy_infos   = save_data.get("EnemyInfos", {})

        # ① 未適用の MoveUnit DisplayInfo を EchelonInfos に反映してからクリア
        #    (MapMove → EnterTactic → TacticResult の流れで EndTurn を経ないため)
        for di in save_data.get("DisplayInfos", []):
            if di.get("Type") == 12:  # HexaDisplayType.MoveUnit
                eid = str(di.get("EntityId", 0))
                loc = di.get("Location", {})
                if eid in echelon_infos:
                    echelon_infos[eid]["Location"] = {
                        "x": loc.get("x", 0),
                        "y": loc.get("y", 0),
                        "z": loc.get("z", 0),
                    }
        save_data["DisplayInfos"] = []

        # ② 勝利した場合: 対戦した敵を EnemyInfos から削除
        #    クライアントの RemoveEnemyHexaUnit / CheckRemovedUnitIsStageClearTargetBoss
        #    が SaveDataDB の EnemyInfos 変化を見て地図を更新・ステージクリアを判定する
        defeated_grade = None  # 倒した敵の Grade (ボス判定に使用)
        if is_win:
            target_id = save_data.pop("_battle_target_entity_id", None)

            # フォールバック①: リクエスト自体に EnemyIndex が含まれる場合
            if target_id is None:
                ei = req.get("EnemyIndex")
                if ei is not None:
                    target_id = int(ei)

            if target_id is not None:
                # EnemyIndex が EntityId として EnemyInfos に存在するか確認
                # (存在しない場合は array index として解釈)
                if str(target_id) in enemy_infos:
                    defeated_grade = enemy_infos[str(target_id)].get("Grade", 0)
                    enemy_infos.pop(str(target_id), None)
                else:
                    enemy_keys = list(enemy_infos.keys())
                    if 0 <= target_id < len(enemy_keys):
                        defeated_grade = enemy_infos[enemy_keys[target_id]].get("Grade", 0)
                        enemy_infos.pop(enemy_keys[target_id], None)
                    else:
                        target_id = None  # 位置ベース探索にフォールスルー

            # フォールバック②: プレイヤーと同タイルにいる敵を探して削除
            if target_id is None:
                player_locs = {
                    (u["Location"]["x"], u["Location"]["y"])
                    for u in echelon_infos.values()
                    if u.get("IsPlayer") and "Location" in u
                }
                for eid, enemy in list(enemy_infos.items()):
                    loc = enemy.get("Location", {})
                    if (loc.get("x"), loc.get("y")) in player_locs:
                        defeated_grade = enemy.get("Grade", 0)
                        enemy_infos.pop(eid, None)
                        break

        # ③ ActionCount を 0 に
        for unit in echelon_infos.values():
            if unit.get("IsPlayer"):
                unit["ActionCount"] = 0

        # ④ 統計更新
        if star1 and star2 and star3:
            save_data["TacticRankSCount"] = save_data.get("TacticRankSCount", 0) + 1
        if end_frame > 0:
            clear_time_msc = int(end_frame / 30) * 1000
            save_data["TacticClearTimeMscSum"] = save_data.get("TacticClearTimeMscSum", 0) + clear_time_msc
        save_data["EnemyClearCount"] = save_data.get("EnemyClearCount", 0) + 1

        # ⑤ ボス撃破 (Grade=3) または全敵撃破でステージクリア
        boss_killed = (defeated_grade == 3)
        if not enemy_infos or boss_killed:
            # EnemyInfos キーを SaveDataDB から完全に削除
            # (公式サーバーは {} ではなくキー自体を返さない)
            save_data.pop("EnemyInfos", None)
            save_data["CampaignState"] = 2
            # アクティブステージを解除
            _active_stages.pop(account_id, None)

    _BP = lambda v: {"rawValue": v}
    display = [
        {"Key": {"Type": 2, "Id": 1}, "Amount": 500, "Multiplier": _BP(10000), "Probability": _BP(10000)},
    ]

    account_db = database.get_account(account_id)

    r = _resp_base()
    r["TacticRank"] = tactic_rank
    r["CampaignStageHistoryDB"] = history_entry
    r["LevelUpCharacterDBs"] = []
    if save_data:
        # 全敵撃破時: DisplayInfos に Type=1 StageRewardInfo を追加してクリア画面をトリガー
        # (公式サーバーの TacticResult フォーマット準拠)
        if "EnemyInfos" not in save_data:
            parcel_inner = _empty_parcel_result(account_db, currency)
            parcel_inner["DisplaySequence"] = display
            parcel_inner["ParcelForMission"] = display
            parcel_inner["BaseAccountExp"] = 10
            save_data["DisplayInfos"] = [
                {
                    "Type": 1,
                    "Parameter": 1,
                    "StageRewardInfo": {
                        "FirstClearReward": [],
                        "ThreeStarReward": [],
                        "StrategyObjectRewards": {},
                        "ParcelResultDB": parcel_inner,
                        "EventContentBonusReward": [],
                        "CampaignStageHistoryDB": history_entry,
                    },
                }
            ]
        r["SaveDataDB"] = save_data
    parcel = _empty_parcel_result(account_db, currency)
    parcel["DisplaySequence"] = display
    parcel["ParcelForMission"] = display
    parcel["BaseAccountExp"] = 10
    r["ParcelResultDB"] = parcel
    return r


def handle_retreat(req: dict, account_id: int) -> dict:
    """Protocol 6009 - Campaign_Retreat"""
    # アクティブステージをクリア
    _active_stages.pop(account_id, None)
    return _resp_base()


def handle_substage_result(req: dict, account_id: int) -> dict:
    """Protocol 6013 - Campaign_SubStageResult"""
    return handle_tactic_result(req, account_id)


def handle_confirm_tutorial_stage(req: dict, account_id: int) -> dict:
    """Protocol 6015 - Campaign_ConfirmTutorialStage"""
    return handle_enter_stage(req, account_id)


def handle_sweep(req: dict, account_id: int) -> dict:
    """Protocol 27000 - ContentSweep_Request"""
    stage_id   = req.get("StageId", 1011101)
    count      = max(req.get("Count", 1), 1)
    content    = req.get("Content", 1)   # ContentType: 3=WeekDungeon, 8=SchoolDungeon
    chapter_id = stage_id // 10000 if stage_id > 10000 else 101

    # ── チケット消費 ─────────────────────────────────────────────────────────
    # ContentType.WeekDungeon=3 → ChaserTotalTicket
    # ContentType.SchoolDungeon=8 → SchoolDungeonTotalTicket
    _CONTENT_TICKET = {3: "ChaserTotalTicket", 8: "SchoolDungeonTotalTicket"}
    ticket_key = _CONTENT_TICKET.get(content)
    if ticket_key:
        currency = database.get_currency(account_id)
        cd = currency.setdefault("CurrencyDict", {})
        current = cd.get(ticket_key, 0)
        cd[ticket_key] = max(0, current - count)
        database.update_currency(account_id, currency)

    _BP = lambda v: {"rawValue": v}

    clear_parcels = []
    for _ in range(count):
        parcels = [
            {"Key": {"Type": 2, "Id": 1}, "Amount": 500, "Multiplier": _BP(10000), "Probability": _BP(10000)},
            {"Key": {"Type": 4, "Id": 10}, "Amount": 1, "Multiplier": _BP(10000), "Probability": _BP(10000)},
        ]
        clear_parcels.append(parcels)

    now = now_iso()
    stage_data = {
        "ChapterUniqueId": chapter_id,
        "StageUniqueId": stage_id,
        "TacticClearCountWithRankSRecord": 1,
        "ClearTurnRecord": 1,
        "Star1Flag": True,
        "Star2Flag": True,
        "Star3Flag": True,
        "LastPlay": now,
        "TodayPlayCount": count,
        "FirstClearRewardReceive": now,
        "StarRewardReceive": now,
    }
    database.upsert_stage_history(account_id, stage_id, stage_data)
    saved = database.get_stage_history(account_id)
    history_entry = next((s for s in saved if s["StageUniqueId"] == stage_id), stage_data)

    currency = database.get_currency(account_id)

    display = [
        {"Key": {"Type": 2, "Id": 1}, "Amount": 500 * count, "Multiplier": _BP(10000), "Probability": _BP(10000)},
        {"Key": {"Type": 4, "Id": 10}, "Amount": count, "Multiplier": _BP(10000), "Probability": _BP(10000)},
    ]

    return {
        "ClearParcels": clear_parcels,
        "BonusParcels": [],
        "ParcelResult": {
            "AccountCurrencyDB": currency,
            "CharacterDBs": [],
            "EquipmentDBs": {},
            "ItemDBs": {},
            "DisplaySequence": display,
            "ParcelForMission": display,
            "BaseAccountExp": 10 * count,
        },
        "CampaignStageHistoryDB": history_entry,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
    }


HANDLERS = {
    6000: handle_campaign_list,
    6001: handle_enter_stage,          # EnterMainStage
    6002: handle_confirm_stage,        # ConfirmMainStage
    6003: handle_deploy_echelon,       # DeployEchelon
    6004: handle_withdraw_echelon,        # WithdrawEchelon
    6005: handle_map_move,             # MapMove
    6006: handle_end_turn,             # EndTurn
    6007: handle_enter_tactic,         # EnterTactic
    6008: handle_tactic_result,        # TacticResult
    6009: handle_retreat,              # Retreat
    6010: lambda req, aid: {**_resp_base(), "ParcelResultDB": None},  # ChapterClearReward
    6011: lambda req, aid: _resp_base(),  # Heal
    6012: handle_enter_stage,          # EnterSubStage
    6013: handle_substage_result,
    6014: lambda req, aid: _resp_base(),  # Portal
    6015: handle_confirm_tutorial_stage,
    6016: lambda req, aid: _resp_base(),  # PurchasePlayCount
    6017: handle_enter_stage,          # EnterTutorialStage
    6018: handle_tactic_result,        # TutorialStageResult
    6019: handle_enter_stage,          # RestartMainStage
    6020: handle_enter_strategy_skip,  # EnterMainStageStrategySkip
    6021: handle_tactic_result,        # MainStageStrategySkipResult
    27000: handle_sweep,               # ContentSweep_Request
}
