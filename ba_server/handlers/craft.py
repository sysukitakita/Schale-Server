"""handlers/craft.py - クラフトチェンバー系プロトコルのハンドラ群 (21000-21005)

公式ダンプ (dumps_craft) 準拠:
  21000 Craft_List      : DBからアクティブクラフトを参照。なければCraftInfosなし。
  21001 Craft_SelectNode: LeafNodeIndex → NodeTier/NodeId を決定して返す。
                          Tier3 選択時は即 nodes に追加 (その後 21002 は呼ばれない)。
  21002 UpdateNodeLevel : CraftNodeType (0=root,1-3=tier) でノードを積み上げ。
                          CraftInfoDB.Nodes はプログレッシブ (設定済み分のみ)。
  21003 BeginProcess    : 蓄積 nodes で DB 保存 (EndTime=now+12h)、CraftInfoDB 返却。
  21004 CompleteProcess : チケット即完了。DB EndTime=now。
  21005 Craft_Reward    : DB削除 + ParcelResultDB(DisplaySequence含む) 返却。
"""

from datetime import datetime, timedelta
import random
from models import now_ticks, now_iso
import db as database

# ──────────────────────────────────────────────
# 定数
# ──────────────────────────────────────────────
_TIME_9999 = "9999-12-31T23:59:59.9999999"
_CRAFT_DURATION_H = 12

# ──────────────────────────────────────────────
# 固定ノードツリー (dumps_craft 由来)
# ──────────────────────────────────────────────
# ルートノードの LeafNodeIds
_ROOT_LEAF_IDS = [11, 2, 5, 170, 10]

# CraftNodeType → 固定ノードデータ
# SeedOffset: root_seed からの加算値 (ダンプ実測値)
_TIER_SPEC = {
    1: {
        "NodeTier": 1, "NodeId": 10, "NodeQuality": 1, "NodeLevel": 1,
        "SeedOffset": 10969,
        "LeafNodeIds": [26, 25, 36, 23, 22],
        "ResultId": 157,
        "CraftNodeResult": {
            "NodeTier": 1,
            "ParcelInfo": {"Key": {"Type": 4, "Id": 5019}, "Amount": 1,
                           "Multiplier": {"rawValue": 10000}, "Probability": {"rawValue": 10000}},
        },
    },
    2: {
        "NodeTier": 2, "NodeId": 23, "NodeQuality": 1, "NodeLevel": 1,
        "SeedOffset": 23457,
        "LeafNodeIds": [3001, 3000, 3002, 3004, 3007],
        "ResultId": 237,
        "CraftNodeResult": {
            "NodeTier": 2,
            "ParcelInfo": {"Key": {"Type": 4, "Id": 4042}, "Amount": 1,
                           "Multiplier": {"rawValue": 10000}, "Probability": {"rawValue": 10000}},
        },
    },
    3: {
        "NodeTier": 3, "NodeId": 3007, "NodeQuality": 1,
        "SeedOffset": 30581,
        "ResultId": 2141,
        "CraftNodeResult": {
            "NodeTier": 3,
            "ParcelInfo": {"Key": {"Type": 4, "Id": 5112}, "Amount": 1,
                           "Multiplier": {"rawValue": 10000}, "Probability": {"rawValue": 10000}},
        },
    },
}

# ノード設定フェーズ用の一時状態 (サーバー再起動でリセット)
_build_state: dict = {}


# ──────────────────────────────────────────────
# ヘルパー
# ──────────────────────────────────────────────
def _get_build_state(account_id: int) -> dict:
    """ノード設定フェーズ用の一時状態を返す。初回呼び出しで初期化。"""
    if account_id not in _build_state:
        _build_state[account_id] = {
            "root_seed": random.randint(100_000_000, 2_000_000_000),
            "slot_open": now_iso(),
            "nodes": [],       # 21002 で積み上げるノードリスト
            "call21002_count": 0,  # 21002 呼び出し回数 (ノード追加フェーズ判定用)
        }
    return _build_state[account_id]


def _make_root_node(seed: int) -> dict:
    return {
        "NodeLevel": 1,
        "NodeRandomSeed": seed,
        "LeafNodeIds": list(_ROOT_LEAF_IDS),
    }


def _make_tier_node(craft_node_type: int, root_seed: int) -> dict:
    spec = _TIER_SPEC[craft_node_type]
    node: dict = {
        "NodeTier":    spec["NodeTier"],
        "NodeId":      spec["NodeId"],
        "NodeQuality": spec["NodeQuality"],
        "NodeRandomSeed": root_seed + spec["SeedOffset"],
        "ResultId":    spec["ResultId"],
        "CraftNodeResult": spec["CraftNodeResult"],
    }
    if "NodeLevel" in spec:
        node["NodeLevel"] = spec["NodeLevel"]
    if "LeafNodeIds" in spec:
        node["LeafNodeIds"] = list(spec["LeafNodeIds"])
    return node


def _strip_internal(d: dict) -> dict:
    """_ プレフィックスの内部キーを除去してクライアントへ送る。"""
    return {k: v for k, v in d.items() if not k.startswith("_")}


# ──────────────────────────────────────────────
#  21000 Craft_List
# ──────────────────────────────────────────────
def handle_craft_list(req: dict, account_id: int) -> dict:
    """DB からアクティブクラフトを参照して返す。
    DB にクラフトがない場合は CraftInfos キーなしで返す (ダンプ 1774254822437 準拠)。"""
    craft = database.get_craft_progress(account_id)
    resp: dict = {
        "Protocol": 21000,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }
    if craft is not None:
        resp["CraftInfos"] = [_strip_internal(craft)]
    return resp


# ──────────────────────────────────────────────
#  21001 Craft_SelectNode
# ──────────────────────────────────────────────
def handle_craft_select_node(req: dict, account_id: int) -> dict:
    """21002 の呼び出し回数 (call21002_count) をもとに確認対象 Tier を決定し返す。
    公式ダンプ分析結果:
      21002 call #1 後 → 21001 で Tier1 (NodeId=10) を確認
      21002 call #2 後 → 21001 で Tier2 (NodeId=23) を確認
      21002 call #3 後 → 21001 で Tier3 (NodeId=3007) を選択 + nodes に即追加
    LeafNodeIds は公式ダンプでも常に [] を返す。"""
    bs = _get_build_state(account_id)
    count = bs["call21002_count"]  # 現在の 21002 呼び出し回数

    if count == 1:      # 1st 21002 の後 → Tier1 確認
        tier, node_id = 1, _TIER_SPEC[1]["NodeId"]
    elif count == 2:    # 2nd 21002 の後 → Tier2 確認
        tier, node_id = 2, _TIER_SPEC[2]["NodeId"]
    elif count >= 3:    # 3rd 21002 の後 → Tier3 選択 (葉ノード: 即 nodes に追加)
        tier, node_id = 3, _TIER_SPEC[3]["NodeId"]
        if len(bs["nodes"]) < 4:  # 重複追加防止
            bs["nodes"].append(_make_tier_node(3, bs["root_seed"]))
    else:               # 21002 未呼び出し (想定外)
        tier, node_id = 1, _TIER_SPEC[1]["NodeId"]

    return {
        "Protocol": 21001,
        "SelectedNodeDB": {
            "NodeTier": tier,
            "NodeId":   node_id,
            "LeafNodeIds": [],  # 公式ダンプでも常に空
        },
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


# ──────────────────────────────────────────────
#  21002 Craft_UpdateNodeLevel
# ──────────────────────────────────────────────
def handle_craft_update_node_level(req: dict, account_id: int) -> dict:
    """21002 の呼び出し回数 (call21002_count) でノードを積み上げる。
    公式ダンプ分析結果:
      call #1 (CraftNodeType=1, 0次ノード確定): nodes=[] → [root], CraftNodeDB=root
      call #2 (CraftNodeType=1, 1次ノード確定): nodes=[root] → [root,T1], CraftNodeDB=T1
      call #3 (CraftNodeType=2, 2次ノード確定): nodes=[root,T1] → [root,T1,T2], CraftNodeDB=T2
    CraftNodeType はノード tier ではなく素材タイプを示すフィールドのため tier 判定には使わない。"""
    bs = _get_build_state(account_id)
    seed = bs["root_seed"]
    count = bs["call21002_count"]
    bs["call21002_count"] += 1

    if count == 0:
        # 1回目: 0次ノード (root) 確定 → root のみ追加
        root_node = _make_root_node(seed)
        bs["nodes"] = [root_node]
        new_node = root_node  # CraftNodeDB = root
    elif count == 1:
        # 2回目: 1次ノード (T1) 確定 → T1 追加
        t1_node = _make_tier_node(1, seed)
        bs["nodes"].append(t1_node)
        new_node = t1_node  # CraftNodeDB = T1
    elif count == 2:
        # 3回目: 2次ノード (T2) 確定 → T2 追加
        t2_node = _make_tier_node(2, seed)
        bs["nodes"].append(t2_node)
        new_node = t2_node  # CraftNodeDB = T2
    else:
        # 4回目以降 (想定外): nodes 変化なし
        new_node = bs["nodes"][-1] if bs["nodes"] else _make_root_node(seed)

    # リクエストからアイテム消費情報を取得して実際に消費する
    # ダンプ準拠: ConsumeRequestDB (単数) → ConsumeItemServerIdAndCounts
    import json
    conn = database.get_conn()
    consumed = {}  # server_id_str → remaining_count
    consume_db = req.get("ConsumeRequestDB", {})
    sid_counts = consume_db.get("ConsumeItemServerIdAndCounts", {})
    for sid_str, count in sid_counts.items():
        sid = int(sid_str)
        item_row = conn.execute("SELECT data FROM items WHERE server_id = ?", (sid,)).fetchone()
        if item_row:
            item = json.loads(item_row["data"])
            item["StackCount"] = max(0, item.get("StackCount", 0) - count)
            conn.execute("UPDATE items SET data = ? WHERE server_id = ?",
                         (json.dumps(item), sid))
            consumed[sid_str] = item["StackCount"]
    if consumed:
        conn.commit()

    # ゴールドも消費 (クラフトにはゴールドコストがある)
    currency = database.get_currency(account_id)
    gold_cost = req.get("ConsumeGoldAmount", 0)
    if gold_cost > 0:
        cd = currency.setdefault("CurrencyDict", {})
        cd["Gold"] = max(0, cd.get("Gold", 0) - gold_cost)
        database.update_currency(account_id, currency)
        currency = database.get_currency(account_id)

    return {
        "Protocol": 21002,
        "CraftInfoDB": {
            "StartTime": _TIME_9999,
            "EndTime": _TIME_9999,
            "CraftSlotOpenDate": bs["slot_open"],
            "Nodes": list(bs["nodes"]),  # プログレッシブ (設定済み分のみ)
        },
        "CraftNodeDB": new_node,
        "AccountCurrencyDB": currency,
        "ConsumeResultDB": {"UsedItemServerIdAndRemainingCounts": consumed},
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
    }


# ──────────────────────────────────────────────
#  21003 Craft_BeginProcess
# ──────────────────────────────────────────────
def handle_craft_begin_process(req: dict, account_id: int) -> dict:
    """製造開始。蓄積した nodes を使って DB に保存 (EndTime=now+12h)。"""
    bs = _get_build_state(account_id)
    from datetime import timezone
    _jst = timezone(timedelta(hours=9))
    now = datetime.now(_jst)

    craft = {
        "StartTime": now.strftime("%Y-%m-%dT%H:%M:%S"),
        "EndTime":   (now + timedelta(hours=_CRAFT_DURATION_H)).strftime("%Y-%m-%dT%H:%M:%S"),
        "CraftSlotOpenDate": bs["slot_open"],
        "Nodes": list(bs["nodes"]),
    }
    database.save_craft_progress(account_id, craft)
    _build_state.pop(account_id, None)

    return {
        "Protocol": 21003,
        "CraftInfoDB": craft,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


# ──────────────────────────────────────────────
#  21004 Craft_CompleteProcess
# ──────────────────────────────────────────────
def handle_craft_complete_process(req: dict, account_id: int) -> dict:
    """チケット即完了。DB の EndTime を now に更新して返す。"""
    craft = database.get_craft_progress(account_id)
    if craft is None:
        craft = {
            "StartTime": now_iso(),
            "EndTime":   now_iso(),
            "CraftSlotOpenDate": now_iso(),
            "Nodes": [],
        }

    craft["EndTime"] = now_iso()
    database.save_craft_progress(account_id, craft)

    currency = database.get_currency(account_id)
    ticket_item = next(
        ({"Type": 4, "ServerId": i["ServerId"], "UniqueId": i["UniqueId"], "StackCount": i["StackCount"]}
         for i in database.get_items(account_id) if i.get("UniqueId") == 2),
        None,
    )

    return {
        "Protocol": 21004,
        "AccountCurrencyDB": currency,
        "CraftInfoDB": _strip_internal(craft),
        "TicketItemDB": ticket_item,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


# ──────────────────────────────────────────────
#  21005 Craft_Reward
# ──────────────────────────────────────────────
def handle_craft_reward(req: dict, account_id: int) -> dict:
    """報酬受け取り。DB からクラフトを削除し ParcelResultDB を返す。"""
    craft = database.get_craft_progress(account_id)
    if craft is None:
        craft = {}

    items_by_uid = {i["UniqueId"]: i for i in database.get_items(account_id)}
    item_dbs: dict = {}
    display_seq: list = []

    for node in craft.get("Nodes", []):
        result = node.get("CraftNodeResult")
        if not result:
            continue
        parcel = result.get("ParcelInfo", {})
        key = parcel.get("Key", {})
        uid = key.get("Id")
        if not uid:
            continue
        item = items_by_uid.get(uid)
        if item:
            item_dbs[str(item["ServerId"])] = {
                "Type": 4, "ServerId": item["ServerId"],
                "UniqueId": uid, "StackCount": item["StackCount"],
            }
        display_seq.append({
            "Key": key,
            "Amount": parcel.get("Amount", 1),
            "Multiplier": parcel.get("Multiplier", {"rawValue": 10000}),
            "Probability": parcel.get("Probability", {"rawValue": 10000}),
        })

    database.delete_craft_progress(account_id)

    return {
        "Protocol": 21005,
        "ParcelResultDB": {
            "ItemDBs": item_dbs,
            "DisplaySequence": display_seq,
            "ParcelForMission": display_seq,
        },
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
        "MissionProgressDBs": [],
    }


HANDLERS = {
    21000: handle_craft_list,
    21001: handle_craft_select_node,
    21002: handle_craft_update_node_level,
    21003: handle_craft_begin_process,
    21004: handle_craft_complete_process,
    21005: handle_craft_reward,
}
