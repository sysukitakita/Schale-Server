"""unit_excel.py - CampaignUnitExcel データのルックアップ

ba_debug/campaign_unit_excel.json を読み込み、
ユニットID → Excel データのマッピングを提供する。

主なフィールド:
  MoveRange  : 移動可能マス数 (全ユニット=1)
  AIMoveType : "None" | "Guard" | "Pursuit"
  Grade      : "Grade1" | "Grade2" | "Grade3" | "Boss"
"""
import json
import os
import sys

_DIR  = os.path.dirname(os.path.abspath(__file__))
_DATA_DIR = os.path.join(_DIR, "data")
# ba_server/data/campaign_unit_excel.json を優先、無ければ旧パス (ba_debug/) にフォールバック
_JSON_PRIMARY = os.path.join(_DATA_DIR, "campaign_unit_excel.json")
_JSON_LEGACY  = os.path.join(os.path.dirname(_DIR), "ba_debug", "campaign_unit_excel.json")

_data: dict[int, dict] = {}


def _ensure_loaded():
    global _data
    if _data:
        return

    json_path = _JSON_PRIMARY if os.path.isfile(_JSON_PRIMARY) else _JSON_LEGACY

    # どちらにも無ければ自動ダウンロード・抽出を試みる
    if not os.path.isfile(json_path):
        try:
            from data_manager import ensure_campaign_unit_excel
            ensure_campaign_unit_excel()
        except Exception as e:
            print(f"[unit_excel] 自動ダウンロード失敗: {e}", file=sys.stderr)
        json_path = _JSON_PRIMARY if os.path.isfile(_JSON_PRIMARY) else _JSON_LEGACY

    try:
        with open(json_path, encoding="utf-8") as f:
            rows = json.load(f)
        _data = {r["Id"]: r for r in rows}
        print(f"[unit_excel] {len(_data)} ユニット読み込み完了", file=sys.stderr)
    except Exception as e:
        print(f"[unit_excel] 読み込み失敗: {e}", file=sys.stderr)


def get(unit_id: int) -> dict:
    """ユニットIDに対応する CampaignUnitExcel データを返す。見つからない場合は {}。"""
    _ensure_loaded()
    return _data.get(unit_id, {})
