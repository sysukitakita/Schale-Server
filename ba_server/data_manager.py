"""data_manager.py - ゲームデータの自動取得・管理

公式CDNからHexaMap / ExcelDB.db をダウンロードし、
サーバーが必要とするデータファイルを自動的に準備する。

download_tables.py のCDN取得ロジックを組み込み、
サーバー起動時に不足データを自動補完する。
"""

import json
import os
import struct
import sys
from base64 import b64encode
from zipfile import ZipFile

_DIR = os.path.dirname(os.path.abspath(__file__))

# ── パス定義 ─────────────────────────────────────────────────
HEXA_MAP_DIR = os.path.join(_DIR, "hexa_map")
_DATA_DIR = os.path.join(_DIR, "data")
os.makedirs(_DATA_DIR, exist_ok=True)
CAMPAIGN_UNIT_JSON = os.path.join(_DATA_DIR, "campaign_unit_excel.json")
SHOP_PARCEL_JSON = os.path.join(_DATA_DIR, "shop_parcel_map.json")
SHOP_COST_JSON = os.path.join(_DATA_DIR, "shop_cost_map.json")
ITEM_IDS_JSON = os.path.join(_DATA_DIR, "item_ids.json")
CAMPAIGN_STAGES_JSON = os.path.join(_DATA_DIR, "campaign_stages.json")
SCENARIO_IDS_JSON = os.path.join(_DATA_DIR, "scenario_ids.json")
EQUIPMENT_IDS_JSON = os.path.join(_DATA_DIR, "equipment_ids.json")
ELIMINATE_RAID_SEASONS_JSON = os.path.join(_DATA_DIR, "eliminate_raid_seasons.json")
MEMORY_LOBBY_IDS_JSON = os.path.join(_DATA_DIR, "memory_lobby_ids.json")

# CDN ダウンロード先 (一時)
_CACHE_DIR = os.path.join(_DIR, ".cache")
_EXCEL_DB_PATH = os.path.join(_CACHE_DIR, "ExcelDB.db")
_HEXA_ZIP_PATH = os.path.join(_CACHE_DIR, "HexaMap.zip")

# JP サーバー情報
_SERVER_INFO_URL = (
    "https://yostar-serverinfo.bluearchiveyostar.com/"
    "r90_67_0hkp7rg02pe8a888qd2y.json"
)
_TARGET_FILES = {"HexaMap.zip", "ExcelDB.db"}

# SQLCipher 設定 (ExcelDB 復号用)
_SQLCIPHER_KEY_HEX = "efa143094711b6563ec2132d4d6bbe8533d4e291ed4820bdb515b26bb57bb3f0"
_SQLCIPHER_LICENSE = ":cid:001VJ00000czsiYYAQ:platform:26:expire:never:version:1:libver:4.10.0:hmac:845cbd344077b216dea829b792234d3e0be233ac"

# ゲームインストールパス (sqlcipher.dll 検索用)
_GAME_DIRS = [
    r"D:\YostarGames\BlueArchive_JP",
    r"C:\YostarGames\BlueArchive_JP",
    os.path.expandvars(r"%LOCALAPPDATA%\YostarGames\BlueArchive_JP"),
]


# =====================================================================
#  MersenneTwister (MT19937) — HexaMap.zip パスワード生成用
# =====================================================================
class _MersenneTwister:
    N = 624; M = 397
    MATRIX_A = 0x9908B0DF; UPPER_MASK = 0x80000000; LOWER_MASK = 0x7FFFFFFF

    def __init__(self, seed: int):
        self.mt = [0] * self.N
        self.mti = self.N
        self.mag01 = [0, self.MATRIX_A]
        self.mt[0] = seed & 0xFFFFFFFF
        for i in range(1, self.N):
            self.mt[i] = (1812433253 * (self.mt[i-1] ^ (self.mt[i-1] >> 30)) + i) & 0xFFFFFFFF
        self.mti = self.N

    def _genrand_int32(self) -> int:
        if self.mti >= self.N:
            for kk in range(self.N - self.M):
                y = (self.mt[kk] & self.UPPER_MASK) | (self.mt[kk+1] & self.LOWER_MASK)
                self.mt[kk] = self.mt[kk + self.M] ^ (y >> 1) ^ self.mag01[y & 1]
            for kk in range(self.N - self.M, self.N - 1):
                y = (self.mt[kk] & self.UPPER_MASK) | (self.mt[kk+1] & self.LOWER_MASK)
                self.mt[kk] = self.mt[kk + (self.M - self.N)] ^ (y >> 1) ^ self.mag01[y & 1]
            y = (self.mt[self.N-1] & self.UPPER_MASK) | (self.mt[0] & self.LOWER_MASK)
            self.mt[self.N-1] = self.mt[self.M-1] ^ (y >> 1) ^ self.mag01[y & 1]
            self.mti = 0
        y = self.mt[self.mti]; self.mti += 1
        y ^= y >> 11; y ^= (y << 7) & 0x9D2C5680
        y ^= (y << 15) & 0xEFC60000; y ^= y >> 18
        return y & 0xFFFFFFFF

    def next_bytes(self, length: int) -> bytes:
        result = b"".join(
            (self._genrand_int32() >> 1).to_bytes(4, "little", signed=False)
            for _ in range(0, length, 4)
        )
        return result[:length]


# =====================================================================
#  XXHash — ZIP パスワードシード計算
# =====================================================================
try:
    from xxhash import xxh32_intdigest
    def _calculate_hash(name: str) -> int:
        return xxh32_intdigest(name.encode("utf8") if isinstance(name, str) else name, 0)
except ImportError:
    _calculate_hash = None


class _TableZipFile(ZipFile):
    """パスワード自動生成 ZipFile (xxhash + MT19937)"""
    def __init__(self, file, name: str = None):
        super().__init__(file)
        zip_name = name or (os.path.basename(file) if isinstance(file, str) else "unknown")
        mt = _MersenneTwister(_calculate_hash(zip_name))
        self.password = b64encode(mt.next_bytes(15))

    def open(self, name, mode="r", force_zip64=False):
        return super().open(name, mode, pwd=self.password, force_zip64=force_zip64)


# =====================================================================
#  CDN ダウンロード
# =====================================================================
def _get_base_url() -> str:
    """JP サーバーからカタログルート URL を取得"""
    import requests
    print("[data_manager] CDN 情報を取得中...")
    data = requests.get(_SERVER_INFO_URL, timeout=15).json()
    url = (data["ConnectionGroups"][0]
           ["OverrideConnectionGroups"][-1]
           ["AddressablesCatalogUrlRoot"])
    print(f"  Base URL: {url}")
    return url


def _download_file(url: str, dest: str):
    """ファイルをダウンロード (最大3回リトライ)"""
    import requests
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    for attempt in range(1, 4):
        print(f"  ダウンロード中 (試行 {attempt})...")
        resp = requests.get(url, timeout=120)
        resp.raise_for_status()
        with open(dest, "wb") as f:
            f.write(resp.content)
        print(f"  完了: {len(resp.content)} bytes")
        return
    raise RuntimeError(f"ダウンロードに3回失敗: {url}")


def _download_from_cdn(names: set[str] = None):
    """指定ファイルを CDN から直接ダウンロード。names=None で全ターゲット"""
    base_url = _get_base_url()
    targets = names or _TARGET_FILES
    for name in targets:
        print(f"\n[{name}]")
        dest = os.path.join(_CACHE_DIR, name)
        _download_file(f"{base_url}/TableBundles/{name}", dest)
        if name == "HexaMap.zip":
            _extract_hexamap(dest)


def _extract_hexamap(zip_path: str):
    """HexaMap.zip を hexa_map/ に展開"""
    if _calculate_hash is None:
        print("  [ERROR] xxhash が必要です: pip install xxhash")
        return
    os.makedirs(HEXA_MAP_DIR, exist_ok=True)
    print(f"  HexaMap.zip を展開中...")
    tz = _TableZipFile(zip_path)
    count = 0
    for name in tz.namelist():
        data = tz.read(name)
        out_path = os.path.join(HEXA_MAP_DIR, name)
        with open(out_path, "wb") as f:
            f.write(data)
        count += 1
    print(f"  {count} ファイルを {HEXA_MAP_DIR} に展開完了")


# =====================================================================
#  ExcelDB 復号・データ抽出
# =====================================================================
def _find_sqlcipher_dll() -> str | None:
    """ゲームインストールから sqlcipher.dll を探す"""
    for gdir in _GAME_DIRS:
        dll = os.path.join(gdir, r"BlueArchive_Data\Plugins\x86_64\sqlcipher.dll")
        if os.path.isfile(dll):
            return dll
    return None


def _open_excel_db(db_path: str, dll_path: str):
    """SQLCipher で暗号化された ExcelDB を開く → (db_ptr, dll)"""
    import ctypes
    import base64 as b64mod

    dll = ctypes.CDLL(dll_path)
    # API 型設定
    for name, at, rt in [
        ("sqlite3_open_v2",    [ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p), ctypes.c_int, ctypes.c_char_p], ctypes.c_int),
        ("sqlite3_exec",       [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_char_p)], ctypes.c_int),
        ("sqlite3_prepare_v2", [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_char_p)], ctypes.c_int),
        ("sqlite3_step",       [ctypes.c_void_p], ctypes.c_int),
        ("sqlite3_column_count",[ctypes.c_void_p], ctypes.c_int),
        ("sqlite3_column_name", [ctypes.c_void_p, ctypes.c_int], ctypes.c_char_p),
        ("sqlite3_column_text", [ctypes.c_void_p, ctypes.c_int], ctypes.c_char_p),
        ("sqlite3_column_blob", [ctypes.c_void_p, ctypes.c_int], ctypes.c_void_p),
        ("sqlite3_column_bytes",[ctypes.c_void_p, ctypes.c_int], ctypes.c_int),
        ("sqlite3_column_type", [ctypes.c_void_p, ctypes.c_int], ctypes.c_int),
        ("sqlite3_column_int64",[ctypes.c_void_p, ctypes.c_int], ctypes.c_longlong),
        ("sqlite3_finalize",   [ctypes.c_void_p], ctypes.c_int),
        ("sqlite3_close",      [ctypes.c_void_p], ctypes.c_int),
        ("sqlite3_errmsg",     [ctypes.c_void_p], ctypes.c_char_p),
    ]:
        fn = getattr(dll, name)
        fn.argtypes = at; fn.restype = rt

    db_ptr = ctypes.c_void_p()
    dll.sqlite3_open_v2(db_path.encode(), ctypes.byref(db_ptr), 1, None)

    def ep(sql):
        em = ctypes.c_char_p()
        dll.sqlite3_exec(db_ptr, sql.encode(), None, None, ctypes.byref(em))

    lic_b64 = b64mod.b64encode(_SQLCIPHER_LICENSE.encode()).decode()
    ep(f"PRAGMA cipher_license='{lic_b64}';")
    ep(f"PRAGMA key=\"x'{_SQLCIPHER_KEY_HEX}'\";")
    ep("PRAGMA cipher_compatibility=4;")
    return db_ptr, dll


# ── FlatBuffer ヘルパー ──
def _i32(b, off):
    return struct.unpack_from("<i", b, off)[0] if off + 4 <= len(b) else 0

def _u16(b, off):
    return struct.unpack_from("<H", b, off)[0] if off + 2 <= len(b) else 0

def _fb_parse(data):
    root = struct.unpack_from("<I", data, 0)[0]
    vt_off = struct.unpack_from("<i", data, root)[0]
    vt_pos = root - vt_off
    vt_size = _u16(data, vt_pos)
    n = (vt_size - 4) // 2
    offsets = [_u16(data, vt_pos + 4 + i * 2) for i in range(n)]
    return root, offsets

def _fb_long(data, root, fields, idx):
    if idx >= len(fields) or fields[idx] == 0: return 0
    return struct.unpack_from("<q", data, root + fields[idx])[0]

def _fb_int(data, root, fields, idx):
    if idx >= len(fields) or fields[idx] == 0: return 0
    return struct.unpack_from("<i", data, root + fields[idx])[0]

def _fb_bool(data, root, fields, idx):
    if idx >= len(fields) or fields[idx] == 0: return False
    return data[root + fields[idx]] != 0

def _fb_long_vector(data, root, fields, idx):
    """FlatBuffer: ベクターフィールドから long (int64) の配列を読み取る"""
    if idx >= len(fields) or fields[idx] == 0: return []
    off = root + fields[idx]
    vec_rel = struct.unpack_from("<I", data, off)[0]
    vec_start = off + vec_rel
    if vec_start + 4 > len(data): return []
    count = struct.unpack_from("<I", data, vec_start)[0]
    result = []
    for i in range(count):
        pos = vec_start + 4 + i * 8
        if pos + 8 > len(data): break
        result.append(struct.unpack_from("<q", data, pos)[0])
    return result

def _fb_str(data, root, fields, idx):
    if idx >= len(fields) or fields[idx] == 0: return ""
    off = root + fields[idx]
    str_rel = struct.unpack_from("<I", data, off)[0]
    str_start = off + str_rel
    str_len = struct.unpack_from("<I", data, str_start)[0]
    return data[str_start + 4: str_start + 4 + str_len].decode("utf-8", errors="replace")


def _read_blob(dll, stmt, col):
    import ctypes
    ptr = dll.sqlite3_column_blob(stmt, col)
    sz = dll.sqlite3_column_bytes(stmt, col)
    if not ptr or sz <= 0: return None
    buf = (ctypes.c_ubyte * sz)()
    ctypes.memmove(buf, ptr, sz)
    return bytes(buf)


# ── campaign_unit_excel.json 生成 ──
def _extract_campaign_unit_excel(db_ptr, dll):
    """CampaignUnitDBSchema から campaign_unit_excel.json を生成"""
    import ctypes
    print("[data_manager] CampaignUnitExcel を抽出中...")
    stmt = ctypes.c_void_p()
    dll.sqlite3_prepare_v2(
        db_ptr, b"SELECT Id, Bytes FROM CampaignUnitDBSchema ORDER BY Id",
        -1, ctypes.byref(stmt), None,
    )
    # FlatBuffer field indices (from decode_campaign_unit.py):
    #   0=Id, 1=Key, 2=Name, 6=MoveRange, 7=AIMoveType, 8=Grade
    _GRADE_MAP = {0: "Grade1", 1: "Grade2", 2: "Grade3", 3: "Boss"}
    _AI_MAP = {0: "None", 1: "Guard", 2: "Pursuit"}
    rows = []
    while dll.sqlite3_step(stmt) == 100:  # SQLITE_ROW
        blob = _read_blob(dll, stmt, 1)
        if not blob: continue
        root, fields = _fb_parse(blob)
        uid = _fb_long(blob, root, fields, 0)
        rows.append({
            "Id": uid,
            "MoveRange": _fb_int(blob, root, fields, 6),
            "AIMoveType": _AI_MAP.get(_fb_int(blob, root, fields, 7), "None"),
            "Grade": _GRADE_MAP.get(_fb_int(blob, root, fields, 8), "Grade1"),
        })
    dll.sqlite3_finalize(stmt)

    with open(CAMPAIGN_UNIT_JSON, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    print(f"  {len(rows)} ユニットを {CAMPAIGN_UNIT_JSON} に保存")


# ── shop_parcel_map.json / shop_cost_map.json 生成 ──
def _extract_shop_data(db_ptr, dll):
    """GoodsDBSchema / ShopDBSchema / ShopRefreshDBSchema からショップデータを抽出"""
    import ctypes
    print("[data_manager] ショップデータを抽出中...")

    # GoodsDB 全件読み込み
    stmt = ctypes.c_void_p()
    dll.sqlite3_prepare_v2(db_ptr, b"SELECT Id, Bytes FROM GoodsDBSchema", -1, ctypes.byref(stmt), None)
    goods_parcel = {}  # goods_id -> [parcel_type, parcel_id, amount]
    goods_cost = {}    # goods_id -> [cost_type, cost_id, cost_amount]
    while dll.sqlite3_step(stmt) == 100:
        blob = _read_blob(dll, stmt, 1)
        if not blob or len(blob) < 148: continue
        gid = dll.sqlite3_column_int64(stmt, 0)
        # Reward: [112]=Amount, [128]=ParcelId, [144]=ParcelType
        ra, ri, rt = _i32(blob, 112), _i32(blob, 128), _i32(blob, 144)
        if ra > 0 and ri > 0 and rt > 0:
            goods_parcel[gid] = [rt, ri, ra]
        # Cost: [160]=Amount, [176]=CurrencyId, [188]=CostType
        if len(blob) >= 192:
            ca, ci, ct = _i32(blob, 160), _i32(blob, 176), _i32(blob, 188)
            if ct == 1 and len(blob) >= 196 and _i32(blob, 192) in (2, 4):
                ct = _i32(blob, 192)
            if ca > 0 and ci > 0 and ct > 0:
                goods_cost[gid] = [ct, ci, ca]
    dll.sqlite3_finalize(stmt)
    print(f"  GoodsDB: parcel={len(goods_parcel)} cost={len(goods_cost)}")

    # GoodsId 取得ヘルパー (ShopDBSchema: vtable field 5 = vector)
    def _goods_from_shopdb(b):
        root_off = _i32(b, 0)
        if root_off <= 0 or root_off >= len(b): return None
        soff = _i32(b, root_off)
        vt = root_off - soff
        if vt < 0 or vt + 4 > len(b): return None
        vt_sz = _u16(b, vt)
        f5 = vt + 4 + 5 * 2
        if f5 + 2 > vt + vt_sz: return None
        f5_off = _u16(b, f5)
        if f5_off == 0: return None
        f5_abs = root_off + f5_off
        if f5_abs + 4 > len(b): return None
        vec_rel = struct.unpack_from("<I", b, f5_abs)[0]
        if vec_rel == 0: return None
        vec_start = f5_abs + vec_rel
        if vec_start + 8 > len(b): return None
        if _i32(b, vec_start) <= 0: return None
        return _i32(b, vec_start + 4)

    # GoodsId 取得ヘルパー (ShopRefreshDBSchema: vtable field 3 = int32)
    def _goods_from_refresh(b):
        root_off = _i32(b, 0)
        if root_off <= 0 or root_off >= len(b): return None
        soff = _i32(b, root_off)
        vt = root_off - soff
        if vt < 0 or vt + 4 > len(b): return None
        vt_sz = _u16(b, vt)
        f3 = vt + 4 + 3 * 2
        if f3 + 2 > vt + vt_sz: return None
        f3_off = _u16(b, f3)
        if f3_off == 0: return None
        abs_pos = root_off + f3_off
        if abs_pos + 4 > len(b): return None
        return _i32(b, abs_pos)

    # ShopDBSchema
    parcel_map = {}; cost_map = {}
    stmt = ctypes.c_void_p()
    dll.sqlite3_prepare_v2(db_ptr, b"SELECT Id, Bytes FROM ShopDBSchema", -1, ctypes.byref(stmt), None)
    while dll.sqlite3_step(stmt) == 100:
        blob = _read_blob(dll, stmt, 1)
        if not blob: continue
        sid = dll.sqlite3_column_int64(stmt, 0)
        gid = _goods_from_shopdb(blob)
        if gid is not None:
            if gid in goods_parcel: parcel_map[str(sid)] = goods_parcel[gid]
            if gid in goods_cost:   cost_map[str(sid)] = goods_cost[gid]
    dll.sqlite3_finalize(stmt)

    # ShopRefreshDBSchema (優先)
    stmt = ctypes.c_void_p()
    dll.sqlite3_prepare_v2(db_ptr, b"SELECT Id, Bytes FROM ShopRefreshDBSchema", -1, ctypes.byref(stmt), None)
    while dll.sqlite3_step(stmt) == 100:
        blob = _read_blob(dll, stmt, 1)
        if not blob: continue
        sid = dll.sqlite3_column_int64(stmt, 0)
        gid = _goods_from_refresh(blob)
        if gid is not None:
            if gid in goods_parcel: parcel_map[str(sid)] = goods_parcel[gid]
            if gid in goods_cost:   cost_map[str(sid)] = goods_cost[gid]
    dll.sqlite3_finalize(stmt)

    with open(SHOP_PARCEL_JSON, "w", encoding="utf-8") as f:
        json.dump(parcel_map, f, separators=(",", ":"))
    with open(SHOP_COST_JSON, "w", encoding="utf-8") as f:
        json.dump(cost_map, f, separators=(",", ":"))
    print(f"  shop_parcel_map.json: {len(parcel_map)} エントリ")
    print(f"  shop_cost_map.json: {len(cost_map)} エントリ")


# ── item_ids.json 生成 ──
def _extract_item_ids(db_ptr, dll):
    """ItemDBSchema から全アイテム UniqueId を抽出"""
    import ctypes
    print("[data_manager] ItemDBSchema からアイテムIDを抽出中...")
    stmt = ctypes.c_void_p()
    rc = dll.sqlite3_prepare_v2(
        db_ptr, b"SELECT Id FROM ItemDBSchema ORDER BY Id",
        -1, ctypes.byref(stmt), None,
    )
    if rc != 0:
        err = dll.sqlite3_errmsg(db_ptr)
        print(f"  [ERROR] ItemDBSchema クエリ失敗: {err.decode() if err else rc}")
        return
    ids = []
    while dll.sqlite3_step(stmt) == 100:  # SQLITE_ROW
        ids.append(dll.sqlite3_column_int64(stmt, 0))
    dll.sqlite3_finalize(stmt)

    with open(ITEM_IDS_JSON, "w", encoding="utf-8") as f:
        json.dump(ids, f, separators=(",", ":"))
    print(f"  {len(ids)} アイテムIDを {ITEM_IDS_JSON} に保存")


# ── campaign_stages.json 生成 ──
def _extract_campaign_stages(db_ptr, dll):
    """CampaignStageDBSchema から全ステージIDを抽出"""
    import ctypes
    print("[data_manager] CampaignStageDBSchema からステージデータを抽出中...")
    stmt = ctypes.c_void_p()
    rc = dll.sqlite3_prepare_v2(
        db_ptr, b"SELECT Id, Bytes FROM CampaignStageDBSchema ORDER BY Id",
        -1, ctypes.byref(stmt), None,
    )
    if rc != 0:
        err = dll.sqlite3_errmsg(db_ptr)
        print(f"  [ERROR] CampaignStageDBSchema クエリ失敗: {err.decode() if err else rc}")
        return
    stages = []
    while dll.sqlite3_step(stmt) == 100:  # SQLITE_ROW
        stage_id = dll.sqlite3_column_int64(stmt, 0)
        # FlatBuffer から ChapterUniqueId を取得試行 (field index 1 = long)
        chapter_id = 0
        blob = _read_blob(dll, stmt, 1)
        if blob and len(blob) >= 16:
            try:
                root, fields = _fb_parse(blob)
                chapter_id = _fb_long(blob, root, fields, 1)
            except Exception:
                pass
        # フォールバック: StageUniqueId の上位桁から ChapterUniqueId を推定
        if chapter_id <= 0:
            chapter_id = stage_id // 10000
        stages.append({"StageUniqueId": stage_id, "ChapterUniqueId": chapter_id})
    dll.sqlite3_finalize(stmt)

    with open(CAMPAIGN_STAGES_JSON, "w", encoding="utf-8") as f:
        json.dump(stages, f, ensure_ascii=False, separators=(",", ":"))
    print(f"  {len(stages)} ステージを {CAMPAIGN_STAGES_JSON} に保存")


# ── scenario_ids.json 生成 ──
def _extract_scenario_ids(db_ptr, dll):
    """ScenarioScriptDBSchema / ScenarioModeDBSchema からシナリオIDを抽出"""
    import ctypes
    print("[data_manager] シナリオIDを抽出中...")

    # ScenarioScriptDBSchema: DISTINCT GroupId → 個別シナリオID
    stmt = ctypes.c_void_p()
    rc = dll.sqlite3_prepare_v2(
        db_ptr, b"SELECT DISTINCT GroupId FROM ScenarioScriptDBSchema ORDER BY GroupId",
        -1, ctypes.byref(stmt), None,
    )
    scenario_ids = []
    if rc == 0:
        while dll.sqlite3_step(stmt) == 100:
            scenario_ids.append(dll.sqlite3_column_int64(stmt, 0))
        dll.sqlite3_finalize(stmt)
    else:
        print("  [WARN] ScenarioScriptDBSchema クエリ失敗")

    # ScenarioModeDBSchema: ModeId → ストーリーモード/グループID
    stmt = ctypes.c_void_p()
    rc = dll.sqlite3_prepare_v2(
        db_ptr, b"SELECT ModeId FROM ScenarioModeDBSchema ORDER BY ModeId",
        -1, ctypes.byref(stmt), None,
    )
    group_ids = []
    if rc == 0:
        while dll.sqlite3_step(stmt) == 100:
            group_ids.append(dll.sqlite3_column_int64(stmt, 0))
        dll.sqlite3_finalize(stmt)
    else:
        print("  [WARN] ScenarioModeDBSchema クエリ失敗")

    data = {"scenario_ids": scenario_ids, "group_ids": group_ids}
    with open(SCENARIO_IDS_JSON, "w", encoding="utf-8") as f:
        json.dump(data, f, separators=(",", ":"))
    print(f"  シナリオID: {len(scenario_ids)}, グループID: {len(group_ids)} → {SCENARIO_IDS_JSON}")


# ── equipment_ids.json 生成 ──
# ── eliminate_raid_seasons.json 生成 ──
def _extract_eliminate_raid_seasons(db_ptr, dll):
    """EliminateRaidSeasonManageDBSchema からシーズン情報を抽出"""
    import ctypes
    print("[data_manager] 大決戦シーズンデータを抽出中...")
    stmt = ctypes.c_void_p()
    # カラム名が SeasonId の可能性があるため、Bytes のみ取得
    sql = b"SELECT Bytes FROM EliminateRaidSeasonManageExcelDBSchema"
    rc = dll.sqlite3_prepare_v2(db_ptr, sql, -1, ctypes.byref(stmt), None)
    if rc != 0:
        err = dll.sqlite3_errmsg(db_ptr)
        err_str = err.decode("utf-8", errors="replace") if err else "unknown"
        print(f"  [WARN] クエリ失敗 (rc={rc}): {err_str}")
        # フォールバック: Excel なしの名前を試行
        sql = b"SELECT Bytes FROM EliminateRaidSeasonManageDBSchema"
        rc = dll.sqlite3_prepare_v2(db_ptr, sql, -1, ctypes.byref(stmt), None)
        if rc != 0:
            err = dll.sqlite3_errmsg(db_ptr)
            err_str = err.decode("utf-8", errors="replace") if err else "unknown"
            print(f"  [WARN] フォールバックも失敗 (rc={rc}): {err_str}")
    seasons = []
    if rc == 0:
        while dll.sqlite3_step(stmt) == 100:
            blob = _read_blob(dll, stmt, 0)
            if not blob:
                continue
            try:
                root, fields = _fb_parse(blob)
                season_id = _fb_long(blob, root, fields, 0)
                group1 = _fb_str(blob, root, fields, 8)
                group2 = _fb_str(blob, root, fields, 9)
                group3 = _fb_str(blob, root, fields, 10)
                groups = [g for g in [group1, group2, group3] if g]
                # field[14] = SeasonRewardId (vector of long)
                reward_ids = _fb_long_vector(blob, root, fields, 14)
                if season_id > 0 and groups:
                    seasons.append({
                        "SeasonId": season_id,
                        "BossGroups": groups,
                        "SeasonRewardIds": reward_ids,
                    })
            except Exception:
                continue
        dll.sqlite3_finalize(stmt)
    else:
        print("  [WARN] EliminateRaidSeasonManageDBSchema クエリ失敗")

    # ボスグループ名からベース名を抽出してユニーク一覧を作成
    boss_bases = set()
    for s in seasons:
        for g in s["BossGroups"]:
            # "Hieronymus_Street_HeavyArmor" → "Hieronymus_Street"
            parts = g.rsplit("_", 1)
            if len(parts) == 2 and parts[1] in ("HeavyArmor", "Unarmed", "LightArmor",
                                                   "ElasticArmor", "Normal", "Special"):
                boss_bases.add(parts[0])
            else:
                boss_bases.add(g)

    data = {"seasons": seasons, "boss_names": sorted(boss_bases)}
    with open(ELIMINATE_RAID_SEASONS_JSON, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"  {len(seasons)} シーズン, {len(boss_bases)} ボスを {ELIMINATE_RAID_SEASONS_JSON} に保存")


def _extract_equipment_ids(db_ptr, dll):
    """EquipmentDBSchema から装備IDを抽出"""
    import ctypes
    print("[data_manager] 装備IDを抽出中...")
    stmt = ctypes.c_void_p()
    rc = dll.sqlite3_prepare_v2(
        db_ptr, b"SELECT Id FROM EquipmentDBSchema ORDER BY Id",
        -1, ctypes.byref(stmt), None,
    )
    ids = []
    if rc == 0:
        while dll.sqlite3_step(stmt) == 100:
            ids.append(dll.sqlite3_column_int64(stmt, 0))
        dll.sqlite3_finalize(stmt)
    else:
        print("  [WARN] EquipmentDBSchema クエリ失敗")

    with open(EQUIPMENT_IDS_JSON, "w", encoding="utf-8") as f:
        json.dump(ids, f, separators=(",", ":"))
    print(f"  {len(ids)} 装備IDを {EQUIPMENT_IDS_JSON} に保存")


def _extract_memory_lobby_ids(db_ptr, dll):
    """MemoryLobbyDBSchema から全メモリアルロビーIDを抽出"""
    import ctypes
    print("[data_manager] MemoryLobbyDBSchema からメモリアルロビーIDを抽出中...")
    stmt = ctypes.c_void_p()
    rc = dll.sqlite3_prepare_v2(
        db_ptr, b"SELECT Id FROM MemoryLobbyDBSchema ORDER BY Id",
        -1, ctypes.byref(stmt), None,
    )
    ids = []
    if rc == 0:
        while dll.sqlite3_step(stmt) == 100:
            ids.append(dll.sqlite3_column_int64(stmt, 0))
        dll.sqlite3_finalize(stmt)
    else:
        print("  [WARN] MemoryLobbyDBSchema クエリ失敗")

    with open(MEMORY_LOBBY_IDS_JSON, "w", encoding="utf-8") as f:
        json.dump(ids, f, separators=(",", ":"))
    print(f"  {len(ids)} メモリアルロビーIDを {MEMORY_LOBBY_IDS_JSON} に保存")


def _extract_all_from_excel_db():
    """ExcelDB.db をダウンロード・復号してデータを抽出"""
    # ExcelDB.db が .cache に無ければダウンロード
    if not os.path.isfile(_EXCEL_DB_PATH):
        print("[data_manager] ExcelDB.db をダウンロード中...")
        _download_from_cdn({"ExcelDB.db"})

    if not os.path.isfile(_EXCEL_DB_PATH):
        print("[data_manager] ExcelDB.db のダウンロードに失敗しました")
        return False

    dll_path = _find_sqlcipher_dll()
    if not dll_path:
        print("[data_manager] sqlcipher.dll が見つかりません")
        print("  ブルーアーカイブ JP がインストールされている必要があります")
        print(f"  検索パス: {_GAME_DIRS}")
        return False

    print(f"[data_manager] sqlcipher.dll: {dll_path}")
    try:
        db_ptr, dll = _open_excel_db(_EXCEL_DB_PATH, dll_path)
    except Exception as e:
        print(f"[data_manager] ExcelDB 復号失敗: {e}")
        return False

    try:
        if not os.path.isfile(CAMPAIGN_UNIT_JSON):
            _extract_campaign_unit_excel(db_ptr, dll)
        if not os.path.isfile(SHOP_PARCEL_JSON) or not os.path.isfile(SHOP_COST_JSON):
            _extract_shop_data(db_ptr, dll)
        if not os.path.isfile(ITEM_IDS_JSON):
            _extract_item_ids(db_ptr, dll)
        if not os.path.isfile(CAMPAIGN_STAGES_JSON):
            _extract_campaign_stages(db_ptr, dll)
        if not os.path.isfile(SCENARIO_IDS_JSON):
            _extract_scenario_ids(db_ptr, dll)
        if not os.path.isfile(EQUIPMENT_IDS_JSON):
            _extract_equipment_ids(db_ptr, dll)
        if not os.path.isfile(ELIMINATE_RAID_SEASONS_JSON):
            _extract_eliminate_raid_seasons(db_ptr, dll)
        if not os.path.isfile(MEMORY_LOBBY_IDS_JSON):
            _extract_memory_lobby_ids(db_ptr, dll)
    finally:
        dll.sqlite3_close(db_ptr)
    return True


# =====================================================================
#  公開 API
# =====================================================================

def ensure_hexa_maps():
    """hexa_map/ が空または無ければ CDN からダウンロード"""
    if os.path.isdir(HEXA_MAP_DIR) and os.listdir(HEXA_MAP_DIR):
        return True
    if _calculate_hash is None:
        print("[data_manager] xxhash が必要です: pip install xxhash")
        return False
    print("[data_manager] HexaMap が見つかりません — CDN からダウンロードします")
    try:
        _download_from_cdn({"HexaMap.zip"})
        return os.path.isdir(HEXA_MAP_DIR) and len(os.listdir(HEXA_MAP_DIR)) > 0
    except Exception as e:
        print(f"[data_manager] HexaMap ダウンロード失敗: {e}")
        return False


def ensure_campaign_unit_excel():
    """campaign_unit_excel.json が無ければ ExcelDB から抽出"""
    if os.path.isfile(CAMPAIGN_UNIT_JSON):
        return True
    print("[data_manager] campaign_unit_excel.json が見つかりません — ExcelDB から抽出します")
    return _extract_all_from_excel_db()


def ensure_shop_data():
    """shop_parcel_map.json / shop_cost_map.json が無ければ ExcelDB から抽出"""
    if os.path.isfile(SHOP_PARCEL_JSON) and os.path.isfile(SHOP_COST_JSON):
        return True
    print("[data_manager] ショップデータ JSON が見つかりません — ExcelDB から抽出します")
    return _extract_all_from_excel_db()


def ensure_item_ids():
    """item_ids.json が無ければ ExcelDB から抽出"""
    if os.path.isfile(ITEM_IDS_JSON):
        return True
    print("[data_manager] item_ids.json が見つかりません — ExcelDB から抽出します")
    return _extract_all_from_excel_db()


def ensure_campaign_stages():
    """campaign_stages.json が無ければ ExcelDB から抽出"""
    if os.path.isfile(CAMPAIGN_STAGES_JSON):
        return True
    print("[data_manager] campaign_stages.json が見つかりません — ExcelDB から抽出します")
    return _extract_all_from_excel_db()


def ensure_scenario_ids():
    """scenario_ids.json が無ければ ExcelDB から抽出"""
    if os.path.isfile(SCENARIO_IDS_JSON):
        return True
    print("[data_manager] scenario_ids.json が見つかりません — ExcelDB から抽出します")
    return _extract_all_from_excel_db()


def ensure_equipment_ids():
    """equipment_ids.json が無ければ ExcelDB から抽出"""
    if os.path.isfile(EQUIPMENT_IDS_JSON):
        return True
    print("[data_manager] equipment_ids.json が見つかりません — ExcelDB から抽出します")
    return _extract_all_from_excel_db()


def ensure_all():
    """サーバー起動時に呼び出し: 全データファイルの存在を確認・補完"""
    print("\n[data_manager] データファイルを確認中...")
    results = {}

    # HexaMap
    if os.path.isdir(HEXA_MAP_DIR) and os.listdir(HEXA_MAP_DIR):
        count = len([f for f in os.listdir(HEXA_MAP_DIR) if f.endswith(".json")])
        print(f"  [OK] hexa_map/: {count} マップ")
        results["hexa_map"] = True
    else:
        results["hexa_map"] = ensure_hexa_maps()

    # campaign_unit_excel.json
    if os.path.isfile(CAMPAIGN_UNIT_JSON):
        size = os.path.getsize(CAMPAIGN_UNIT_JSON) // 1024
        print(f"  [OK] campaign_unit_excel.json: {size} KB")
        results["campaign_unit"] = True
    else:
        results["campaign_unit"] = ensure_campaign_unit_excel()

    # Shop data
    if os.path.isfile(SHOP_PARCEL_JSON) and os.path.isfile(SHOP_COST_JSON):
        p = os.path.getsize(SHOP_PARCEL_JSON) // 1024
        c = os.path.getsize(SHOP_COST_JSON) // 1024
        print(f"  [OK] shop_parcel_map.json: {p} KB")
        print(f"  [OK] shop_cost_map.json: {c} KB")
        results["shop_data"] = True
    else:
        results["shop_data"] = ensure_shop_data()

    # Item IDs
    if os.path.isfile(ITEM_IDS_JSON):
        with open(ITEM_IDS_JSON, encoding="utf-8") as f:
            count = len(json.load(f))
        print(f"  [OK] item_ids.json: {count} アイテム")
        results["item_ids"] = True
    else:
        results["item_ids"] = ensure_item_ids()

    # Campaign Stages
    if os.path.isfile(CAMPAIGN_STAGES_JSON):
        with open(CAMPAIGN_STAGES_JSON, encoding="utf-8") as f:
            count = len(json.load(f))
        print(f"  [OK] campaign_stages.json: {count} ステージ")
        results["campaign_stages"] = True
    else:
        results["campaign_stages"] = ensure_campaign_stages()

    # Scenario IDs
    if os.path.isfile(SCENARIO_IDS_JSON):
        with open(SCENARIO_IDS_JSON, encoding="utf-8") as f:
            data = json.load(f)
        print(f"  [OK] scenario_ids.json: {len(data.get('scenario_ids', []))} シナリオ, {len(data.get('group_ids', []))} グループ")
        results["scenario_ids"] = True
    else:
        results["scenario_ids"] = ensure_scenario_ids()

    # Equipment IDs
    if os.path.isfile(EQUIPMENT_IDS_JSON):
        with open(EQUIPMENT_IDS_JSON, encoding="utf-8") as f:
            count = len(json.load(f))
        print(f"  [OK] equipment_ids.json: {count} 装備")
        results["equipment_ids"] = True
    else:
        results["equipment_ids"] = ensure_equipment_ids()

    # EliminateRaid Seasons
    if os.path.isfile(ELIMINATE_RAID_SEASONS_JSON):
        with open(ELIMINATE_RAID_SEASONS_JSON, encoding="utf-8") as f:
            data = json.load(f)
        print(f"  [OK] eliminate_raid_seasons.json: {len(data.get('seasons', []))} シーズン, {len(data.get('boss_names', []))} ボス")
        results["eliminate_raid"] = True
    else:
        if not os.path.isfile(ELIMINATE_RAID_SEASONS_JSON):
            _extract_all_from_excel_db()
        results["eliminate_raid"] = os.path.isfile(ELIMINATE_RAID_SEASONS_JSON)

    ok = all(results.values())
    if ok:
        print("[data_manager] 全データファイル準備完了\n")
    else:
        missing = [k for k, v in results.items() if not v]
        print(f"[data_manager] WARNING: 以下のデータが不足しています: {missing}")
        print("  サーバーは起動しますが、一部機能が制限される可能性があります\n")
    return ok
