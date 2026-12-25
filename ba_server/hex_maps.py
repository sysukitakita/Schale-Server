"""hex_maps.py - ステージ別ヘックスマップデータ

公式ダンプ (ba_debug/hexa_map/strategymap_*.json) を読み込み、
SaveDataDB 形式に変換して返す。

変換ロジックは Shittim-Server の HexaMapService.cs と同等。
"""

import copy
import json
import os
import glob as _glob

from unit_excel import get as _get_unit_excel

_DIR = os.path.dirname(os.path.abspath(__file__))
_HEXA_MAP_DIR = os.path.join(_DIR, "hexa_map")

# hexa_map/ が無ければ CDN からダウンロード
if not os.path.isdir(_HEXA_MAP_DIR) or not os.listdir(_HEXA_MAP_DIR):
    try:
        from data_manager import ensure_hexa_maps
        ensure_hexa_maps()
    except Exception as e:
        print(f"[hex_maps] 自動ダウンロード失敗: {e}")


# ── JSON 読み込みとキャッシュ ──────────────────────────────────

_cache: dict[int, dict] = {}


def _load_hexa_map(stage_id: int) -> dict | None:
    """strategymap_{stageId}.json を読み込んで生の dict を返す。"""
    path = os.path.join(_HEXA_MAP_DIR, f"strategymap_{stage_id}.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _convert_to_save_data(raw: dict) -> dict:
    """Shittim-Server JSON → SaveDataDB 形式に変換。

    HexaMapService.cs の AddHexaUnitList / AddHexaStrategyList /
    AddHexaTileList と同じ変換を行う。
    """
    # ── EnemyInfos: hexaUnitList → dict keyed by EntityId ──
    # Mobility / ActionCountMax / StrategySightRange は hexa_map JSON では 0 (プレースホルダー)。
    # 公式サーバーは ExcelDB (CampaignUnitExcel) から実際の値を補完する。
    enemy_infos = {}
    for unit in raw.get("hexaUnitList", []):
        eid  = unit["EntityId"]
        uid  = unit["Id"]
        excl = _get_unit_excel(uid)
        # Grade: "Grade1"=0, "Grade2"=1, "Grade3"=2, "Boss"=3
        # クライアントが CheckRemovedUnitIsStageClearTargetBoss でボス判定に使用
        _GRADE_MAP = {"Grade1": 0, "Grade2": 1, "Grade3": 2, "Boss": 3}
        grade_str = excl.get("Grade", "Grade1")
        grade_int = _GRADE_MAP.get(grade_str, 0)

        enemy_infos[str(eid)] = {
            "EntityId":          eid,
            "ActionCountMax":    1,
            "ActionCount":       1,
            "Mobility":          excl.get("MoveRange", 1),
            "StrategySightRange": 1,
            "Id":                uid,
            "Grade":             grade_int,
            "Rotate":            unit.get("Rotate", {"x": 0.0, "y": 0.0, "z": 0.0}),
            "Location":          unit.get("Location", {"x": 0, "y": 0, "z": 0}),
            "IsPlayer":          False,
        }

    # ── StrategyObjects: hexaStrageyList → dict keyed by EntityId ──
    strategy_objects = {}
    for strat in raw.get("hexaStrageyList", []):
        eid = strat["EntityId"]
        strategy_objects[str(eid)] = {
            "EntityId": eid,
            "Id": strat["Id"],
            "Rotate": strat.get("Rotate", {"x": 0.0, "y": 0.0, "z": 0.0}),
            "Location": strat.get("Location", {"x": 0, "y": 0, "z": 0}),
        }

    # ── TileMapStates: strategy数 + hexaTileList ──
    # HexaMapService.cs の AddHexaTileList と同じ:
    #   まず strategy ごとに空エントリ、次に tile ごとにエントリ
    tile_map_states = {}
    idx = 0
    for _ in raw.get("hexaStrageyList", []):
        tile_map_states[str(idx)] = {}
        idx += 1
    for tile in raw.get("hexaTileList", []):
        tile_map_states[str(idx)] = {
            "Id": idx,
            "CanNotMove": tile.get("CanNotMove", False),
            "IsFog": tile.get("IsFog", False),
            "IsHide": tile.get("IsHide", False),
        }
        idx += 1

    return {
        "LastEnemyEntityId": raw.get("LastEntityId", 0),
        "EnemyInfos": enemy_infos,
        "StrategyObjects": strategy_objects,
        "TileMapStates": tile_map_states,
    }


def _fallback_map() -> dict:
    """JSONが見つからない場合の最小限フォールバック。"""
    return {
        "LastEnemyEntityId": 10002,
        "EnemyInfos": {
            "10001": {
                "EntityId": 10001,
                "ActionCount": 1,
                "Id": 900001,
                "Rotate": {"x": 0.0, "y": 240.0, "z": 0.0},
                "Location": {"x": -1, "y": 1, "z": 0},
            },
            "10002": {
                "EntityId": 10002,
                "ActionCount": 1,
                "Id": 900002,
                "Rotate": {"x": 0.0, "y": 240.0, "z": 0.0},
                "Location": {"x": 0, "y": 0, "z": 0},
            },
        },
        "StrategyObjects": {
            "10003": {
                "EntityId": 10003,
                "Id": 101101,
                "Location": {"x": -2, "y": 2, "z": 0},
            },
        },
        "TileMapStates": {
            "0": {},
            "1": {"Id": 1},
            "2": {"Id": 2},
            "3": {"Id": 3},
        },
    }


# ── 公開 API ──────────────────────────────────────────────────

def get_stage_map(stage_id: int) -> dict:
    """ステージIDに対応する SaveDataDB 用マップデータを返す。"""
    if stage_id in _cache:
        return copy.deepcopy(_cache[stage_id])

    raw = _load_hexa_map(stage_id)
    if raw is not None:
        result = _convert_to_save_data(raw)
        _cache[stage_id] = result
        return copy.deepcopy(result)

    return _fallback_map()


def has_map(stage_id: int) -> bool:
    """公式マップデータがあるかどうか。"""
    return os.path.exists(
        os.path.join(_HEXA_MAP_DIR, f"strategymap_{stage_id}.json")
    )


def available_stages() -> list[int]:
    """利用可能なステージID一覧を返す。"""
    pattern = os.path.join(_HEXA_MAP_DIR, "strategymap_*.json")
    ids = []
    for path in _glob.glob(pattern):
        name = os.path.basename(path)
        try:
            sid = int(name.replace("strategymap_", "").replace(".json", ""))
            ids.append(sid)
        except ValueError:
            pass
    return sorted(ids)
