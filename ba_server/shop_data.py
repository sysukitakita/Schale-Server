"""shop_data.py - ショップデータ JSON ローダー

shop_parcel_map.json / shop_cost_map.json を読み込み、
ShopExcelId → (ParcelType, ParcelId, Amount) 等のマッピングを提供する。

unit_excel.py と同じ遅延読み込みパターン。
"""
import json
import os
import sys

_DIR = os.path.dirname(os.path.abspath(__file__))
_DATA_DIR = os.path.join(_DIR, "data")
_PARCEL_JSON = os.path.join(_DATA_DIR, "shop_parcel_map.json")
_COST_JSON = os.path.join(_DATA_DIR, "shop_cost_map.json")

SHOP_PARCEL: dict[int, tuple[int, int, int]] = {}
SHOP_COST: dict[int, tuple[int, int, int]] = {}

_loaded = False


def _ensure_loaded():
    global _loaded
    if _loaded:
        return
    _loaded = True

    for path, target, label in [
        (_PARCEL_JSON, SHOP_PARCEL, "shop_parcel_map"),
        (_COST_JSON,   SHOP_COST,   "shop_cost_map"),
    ]:
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
            target.clear()
            target.update({int(k): tuple(v) for k, v in raw.items()})
            print(f"[shop_data] {label}: {len(target)} エントリ読み込み完了", file=sys.stderr)
        except FileNotFoundError:
            print(f"[shop_data] {path} が見つかりません", file=sys.stderr)
        except Exception as e:
            print(f"[shop_data] {label} 読み込み失敗: {e}", file=sys.stderr)


def get_parcel(shop_excel_id: int) -> tuple[int, int, int] | None:
    """ShopExcelId に対応する (ParcelType, ParcelId, Amount) を返す。"""
    _ensure_loaded()
    return SHOP_PARCEL.get(shop_excel_id)


def get_cost(shop_excel_id: int) -> tuple[int, int, int] | None:
    """ShopExcelId に対応する (CostParcelType, CostCurrencyId, CostAmount) を返す。"""
    _ensure_loaded()
    return SHOP_COST.get(shop_excel_id)
