"""
main.py - Blue Archive JP ローカルサーバー v2.0

ダンプデータに基づく動的レスポンス生成
公式と同一のレスポンスフォーマットを使用

起動: cd ba_server && python main.py
"""

import json
import base64
import os
import sys
import secrets
from typing import Optional


# ─────────────────────────────────────────────
#  ファイルロギング (stdout を logs.txt にも書き込む)
# ─────────────────────────────────────────────
class _Tee:
    """stdout/stderr を画面とファイルの両方に書き出す"""
    def __init__(self, *files):
        self._files = files

    def write(self, data):
        for f in self._files:
            try:
                f.write(data)
                f.flush()
            except Exception:
                pass

    def flush(self):
        for f in self._files:
            try:
                f.flush()
            except Exception:
                pass

    def fileno(self):
        return self._files[0].fileno()

    def isatty(self):
        return False


_SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
_LOG_PATH = os.path.join(_SERVER_DIR, "output.logs")
_log_file = open(_LOG_PATH, "a", encoding="utf-8", buffering=1)
sys.stdout = _Tee(sys.__stdout__, _log_file)
sys.stderr = _Tee(sys.__stderr__, _log_file)

# HAR 形式リクエストログ
_HAR_PATH = os.path.join(_SERVER_DIR, "requests.har")


def _init_har():
    """HAR ファイルが存在しなければ空のテンプレートを作成する"""
    if os.path.isfile(_HAR_PATH):
        return
    har_template = {
        "log": {
            "version": "1.2",
            "creator": {"name": "ba_server", "version": "2.0"},
            "entries": [],
        }
    }
    with open(_HAR_PATH, "w", encoding="utf-8") as f:
        json.dump(har_template, f, ensure_ascii=False, indent=2)


def _har_log(protocol_id: int, protocol_name: str,
             req_json: dict | None, resp_json: dict | None):
    """リクエスト/レスポンスを HAR entries に追記する"""
    from datetime import datetime, timezone
    try:
        started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        entry = {
            "startedDateTime": started,
            "time": 0,
            "request": {
                "method": "POST",
                "url": f"/api/gateway (Protocol {protocol_id})",
                "httpVersion": "HTTP/1.1",
                "headers": [
                    {"name": "X-Protocol-Id", "value": str(protocol_id)},
                    {"name": "X-Protocol-Name", "value": protocol_name},
                ],
                "queryString": [],
                "cookies": [],
                "headersSize": -1,
                "bodySize": -1,
                "postData": {
                    "mimeType": "application/json",
                    "text": json.dumps(req_json, ensure_ascii=False) if req_json else "",
                },
            },
            "response": {
                "status": 200,
                "statusText": "OK",
                "httpVersion": "HTTP/1.1",
                "headers": [
                    {"name": "Content-Type", "value": "application/json"},
                ],
                "cookies": [],
                "content": {
                    "size": -1,
                    "mimeType": "application/json",
                    "text": json.dumps(resp_json, ensure_ascii=False) if resp_json else "",
                },
                "redirectURL": "",
                "headersSize": -1,
                "bodySize": -1,
            },
            "cache": {},
            "timings": {"send": 0, "wait": 0, "receive": 0},
        }
        # 既存 HAR を読み込んで entries に追記
        if os.path.isfile(_HAR_PATH):
            with open(_HAR_PATH, "r", encoding="utf-8") as f:
                har = json.load(f)
        else:
            har = {"log": {"version": "1.2", "creator": {"name": "ba_server", "version": "2.0"}, "entries": []}}
        har["log"]["entries"].append(entry)
        with open(_HAR_PATH, "w", encoding="utf-8") as f:
            json.dump(har, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

from flask import Flask, request, Response

import crypto
from protocol_map import PROTOCOL_NAMES
from models import now_ticks
import db as database

app = Flask(__name__)

# 管理パネル Blueprint を登録
from admin import admin_bp
app.register_blueprint(admin_bp)

# ─────────────────────────────────────────────
#  セッション管理
# ─────────────────────────────────────────────
# { account_id: (aes_key, aes_iv) }
_session_aes: dict = {}
# pending — 50001 後から 1009 確立前の一時保持
_pending_keys: dict = {}


# ─────────────────────────────────────────────
#  レスポンス生成
# ─────────────────────────────────────────────
def _mx_response(packet_data: dict, aes_key: bytes, aes_iv: bytes,
                 protocol_id: int) -> Response:
    """
    公式サーバーと同一のレスポンスフォーマットを生成:
    - 50001: プレーンJSON (暗号化なし — 鍵交換時はまだAES確立前)
    - その他: {"protocol":"名前","packet":"JSON文字列"} → AES暗号化 → Base64
    """
    packet_data.setdefault("Protocol", protocol_id)

    # 50001 (Queuing_GetCryptoKeys): ラッパー形式で返す
    # クライアントは ParseReceivedString で "protocol" フィールドを Enum.Parse するため必須
    # packet フィールドには内部JSON文字列を入れる (AES暗号化なし)
    if protocol_id == 50001:
        proto_name = PROTOCOL_NAMES.get(protocol_id, f"Protocol_{protocol_id}")
        wrapper = {
            "protocol": proto_name,
            "packet": json.dumps(packet_data, ensure_ascii=False, separators=(',', ':'))
        }
        json_str = json.dumps(wrapper, ensure_ascii=False, separators=(',', ':'))
        print(f"[50001 RESP] {json_str[:300]}")
        resp = Response(json_str, status=200, mimetype="application/json")
        resp.headers["Mx"] = "2"
        return resp

    # 50000/50001 以外には ServerTimeTicks を付与 (50000 は公式レスポンスに ServerTimeTicks なし)
    if protocol_id != 50000:
        packet_data.setdefault("ServerTimeTicks", now_ticks())

    # 通常プロトコル: 常にラッパー (packet は文字列)
    proto_name = PROTOCOL_NAMES.get(protocol_id, f"Protocol_{protocol_id}")
    wrapper = {
        "protocol": proto_name,
        "packet": json.dumps(packet_data, ensure_ascii=False, separators=(',', ':'))
    }
    inner_json = json.dumps(wrapper, ensure_ascii=False, separators=(',', ':'))
    json_bytes = inner_json.encode('utf-8')

    if not aes_key or not aes_iv:
        resp = Response(inner_json, status=200, mimetype="application/json")
    else:
        # AES-CBC 暗号化 + Base64
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        from cryptography.hazmat.backends import default_backend

        pad_len = 16 - (len(json_bytes) % 16)
        padded = json_bytes + bytes([pad_len] * pad_len)

        # AES-CBC の IV は常に16バイト (AES-256でも同様)
        cipher = Cipher(algorithms.AES(aes_key), modes.CBC(aes_iv[:16]),
                        backend=default_backend())
        enc = cipher.encryptor()
        ct = enc.update(padded) + enc.finalize()
        b64_str = base64.b64encode(ct).decode('utf-8')

        print(f"    [ENC] proto={protocol_id} plain={len(json_bytes)}B → ct={len(ct)}B → b64={len(b64_str)}B")
        resp = Response(b64_str, status=200, mimetype="text/plain")

    resp.headers["Mx"] = "2"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


# ─────────────────────────────────────────────
#  Protocol 50001 - RSA鍵交換 (既存維持)
# ─────────────────────────────────────────────
def _handle_handshake(mx_bytes: bytes) -> Response:
    keys = crypto.parse_handshake_packet(mx_bytes)
    if not keys:
        print("[50001] RSA復号失敗 — ダミーキーで続行")
        raw_key = b'\x01' * 32
        raw_iv = b'\x01' * 32
    else:
        raw_key = base64.b64decode(keys["ClientGeneratedKey"])
        raw_iv = base64.b64decode(keys["ClientGeneratedIV"])
        print(f"[50001] 鍵交換成功: key={len(raw_key)}B={raw_key.hex()} iv={len(raw_iv)}B={raw_iv.hex()[:16]}...")

    # ba_mitm_proxy と同じ: session_key = raw_key (フル長), session_iv = raw_iv[:16]
    # ClientGeneratedKey が 32B なら AES-256, 16B なら AES-128 (キー長に依存)
    session_key = raw_key          # フル長 (通常32B → AES-256)
    session_iv  = raw_iv[:16]      # CBC IV は常に 16B
    rid = f"p_{base64.b64encode(session_key[:8]).decode()[:8]}"
    _pending_keys[rid] = (session_key, session_iv)

    # 公式と同じレスポンス: クライアントが送ってきた32バイト全体を暗号化＆署名して返す
    enc_key_b64 = base64.b64encode(raw_key).decode()
    enc_iv_b64 = base64.b64encode(raw_iv).decode()

    signed_key = ""
    signed_iv = ""
    if crypto.PRIVATE_KEY:
        sig_k = crypto.rsa_sign(raw_key)
        sig_i = crypto.rsa_sign(raw_iv)
        if sig_k:
            signed_key = base64.b64encode(sig_k).decode()
        if sig_i:
            signed_iv = base64.b64encode(sig_i).decode()

    # SqlCipherKey / License を AES-CBC + PKCS7 で暗号化する
    # クライアントは同じ session_key/session_iv で復号するため、キー長を合わせる必要がある
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.backends import default_backend

    cipher = Cipher(algorithms.AES(session_key), modes.CBC(session_iv), backend=default_backend())
    
    def _aes_encrypt_base64(data: bytes) -> str:
        # PKCS7 pad
        pad_len = 16 - (len(data) % 16)
        padded = data + bytes([pad_len] * pad_len)
        enc = cipher.encryptor()
        ct = enc.update(padded) + enc.finalize()
        return base64.b64encode(ct).decode()

    # ダミーのDBキーとライセンス (復号後にクライアントがそのまま使うので何でも良いがフォーマットは必須)
    # ★超重要★
    # クライアントは DecryptTextAES で復号した後、その【平文】をさらに Convert.FromBase64String します。
    # 復号結果（平文のBase64文字列）が、公式が定めているTable.zipおよびSQLiteデータベースの共通パスワードと一致しないと
    # ゲームデータのロード(GameDataInitializer)に失敗し ObjectDisposedException で落ちます。
    # Yostar公式から抽出した本物の SqlCipher Key と License をハードコードし、現在の AES 鍵でこれを暗号化して返します。
    
    # 公式抽出データ: 44chars (32bytes DB Key)
    plaintext_k = b"76FDCUcRtlY+whMtTWu+hTPU4pHtSCC9tRWya7V7s/A="
    sql_cipher_key = _aes_encrypt_base64(plaintext_k)

    # 公式抽出データ: 160chars (SQLCipher v4 License String)
    plaintext_l = b"OmNpZDowMDFWSjAwMDAwY3pzaVlZQVE6cGxhdGZvcm06MjY6ZXhwaXJlOm5ldmVyOnZlcnNpb246MTpsaWJ2ZXI6NC4xMC4wOmhtYWM6ODQ1Y2JkMzQ0MDc3YjIxNmRlYTgyOWI3OTIyMzRkM2UwYmUyMzNhYw=="
    sql_cipher_license = _aes_encrypt_base64(plaintext_l)

    resp_data = {
        "Protocol": 50001,
        "EncryptedKey": enc_key_b64,
        "SignedKey": signed_key,
        "EncryptedIV": enc_iv_b64,
        "SignedIV": signed_iv,
        "EncryptedSqlCipherKey": sql_cipher_key,
        "EncryptedSqlCipherLicense": sql_cipher_license,
    }

    return _mx_response(resp_data, session_key, session_iv, 50001)


# ─────────────────────────────────────────────
#  ハンドラディスパッチ
# ─────────────────────────────────────────────
def _dispatch(protocol_id: int, req_json: dict, aes_key: bytes,
              aes_iv: bytes) -> dict:
    """
    プロトコルIDに応じて適切なハンドラを呼び出す。
    アカウント依存データは SQLite DB から動的に生成する。
    """
    from handlers import (login, lobby, content, shop,
                          account, mail, character,
                          campaign, cafe, mission, raid, common, momotalk, craft, story,
                          eliminate_raid)
    import session as session_store

    # ── セッション不要なプロトコル ──────────────────────────────
    if protocol_id == 50000:
        return login.handle_queuing_get_ticket(req_json)
    if protocol_id == 1009:
        return account.handle_check_yostar(req_json, 0, aes_key, aes_iv)
    if protocol_id == 3:
        return login.handle_network_time_sync(req_json)

    # ── セッション検証 ───────────────────────────────────────────
    account_id = session_store.validate_session(req_json.get("SessionKey"))
    if account_id is None:
        # セッション切れ/再起動後: DB の最初のアカウントにフォールバック
        account_id = database.get_first_account_id()
        if account_id is None:
            print(f"[dispatch] ERROR: Protocol {protocol_id} — アカウントなし")
            return {"Protocol": protocol_id, "ServerTimeTicks": now_ticks()}
        print(f"[dispatch] WARN: Protocol {protocol_id} — セッション無効、account_id={account_id} にフォールバック")

    # ── 明示的オーバーライド ─────────────────────────────────────
    # 1017 は旧プロトコル番号だが account.handle_login_sync で処理 (1019 と同じ構造)
    if protocol_id == 1017:
        return account.handle_login_sync(req_json, account_id)
    if protocol_id == 37000:
        return login.handle_proof_token_request(req_json, account_id)
    if protocol_id == 37001:
        return login.handle_proof_token_submit(req_json, account_id)

    # ── 動的ハンドラ群 (HANDLERS dict で管理) ───────────────────
    for module in (account, mail, character, shop, campaign, cafe, mission, raid, eliminate_raid, common, momotalk, craft):
        if protocol_id in module.HANDLERS:
            try:
                return module.HANDLERS[protocol_id](req_json, account_id)
            except Exception as e:
                import traceback
                print(f"[dispatch] ERROR in handler for Protocol {protocol_id}: {e}")
                traceback.print_exc()
                return {"Protocol": protocol_id, "ServerTimeTicks": now_ticks(), "ServerNotification": 8}

    # ── 静的コンテンツ系 (dumps_old_4 ベース) ────────────────────
    if protocol_id in (24000, 24001):
        return lobby.handle_academy(protocol_id, req_json, account_id)
    if protocol_id == 25003:
        return content.handle_conquest_event_rewards(req_json)
    if protocol_id == 26000:
        return content.handle_content_save_get(req_json)
    if protocol_id == 15002:
        return content.handle_world_raid_check(req_json)
    if protocol_id == 36001:
        return content.handle_billing_purchase_list(req_json)
    if protocol_id == 28019:
        return content.handle_clan_check(req_json)
    if protocol_id == 43010:
        return content.handle_field_raid(req_json)
    if protocol_id == 29002:
        return content.handle_shop_cash_list(req_json)
    if protocol_id == 29003:
        return content.handle_billing_purchase_free(req_json, account_id)
    if protocol_id == 19000:
        return common._handle_scenario_list(req_json, account_id)
    if protocol_id == 19009:
        return story.handle_scenario_enter_stage(req_json, account_id)
    if protocol_id == 19010:
        return story.handle_scenario_confirm_stage(req_json, account_id)
    if protocol_id == 19013:
        return story.handle_scenario_map_move(req_json, account_id)
    if protocol_id == 19014:
        return story.handle_scenario_end_turn(req_json, account_id)
    if protocol_id == 19015:
        return story.handle_scenario_enter_tactic(req_json, account_id)
    if protocol_id == 19016:
        return story.handle_scenario_tactic_result(req_json, account_id)
    if protocol_id == 19001:
        return content.handle_scenario_clear(req_json, account_id)
    if protocol_id == 19002:
        return content.handle_scenario_group_history_update(req_json, account_id)
    if protocol_id == 19003:
        return content.handle_scenario_skip(req_json)

    # ── フォールバック ───────────────────────────────────────────
    print(f"[dispatch] 未実装 Protocol {protocol_id} — 空レスポンス")
    return {"Protocol": protocol_id, "ServerTimeTicks": now_ticks(), "ServerNotification": 8}


# ─────────────────────────────────────────────
#  メイン API エンドポイント
# ─────────────────────────────────────────────
@app.route("/api/gateway", methods=["POST"])
def gateway():
    body = request.get_data()
    print(f"\n[RAW] POST /api/gateway from {request.remote_addr} body={len(body)}B ct={request.content_type}")
    if not body:
        print("[RAW] empty body")
        return Response(b"", status=200)

    mx_bytes = crypto.extract_mx_from_multipart(body)
    if not mx_bytes:
        mx_bytes = body if len(body) >= 10 else None
    if not mx_bytes:
        print("[RAW] failed to extract mx_bytes")
        return Response(b"", status=200)

    protocol_id = crypto.get_protocol_id(mx_bytes)
    print(f"[RAW] mx={len(mx_bytes)}B proto_raw={protocol_id}")
    if protocol_id == 0:
        print("[RAW] protocol_id=0, skipping")
        return Response(b"", status=200)

    kl = mx_bytes[8] if len(mx_bytes) >= 10 else 0
    il = mx_bytes[9] if len(mx_bytes) >= 10 else 0
    print(f"\n>>> Protocol {protocol_id} ({PROTOCOL_NAMES.get(protocol_id, '?')}) [{len(mx_bytes)}B | kl={kl} il={il}]")

    if protocol_id == 50001:
        return _handle_handshake(mx_bytes)

    # AES鍵の決定 — ba_mitm_proxyと同じ: session_key=フル長, session_iv=16B
    aes_key_s: Optional[bytes] = None
    aes_iv_s: Optional[bytes] = None
    if _pending_keys:
        _, (aes_key_s, aes_iv_s) = next(reversed(_pending_keys.items()))
    print(f"    [AES] key={'SET(%dB)' % len(aes_key_s) if aes_key_s else 'NONE'}")

    # リクエスト復号
    req_json = None
    if isinstance(aes_key_s, bytes) and isinstance(aes_iv_s, bytes):
        req_json = crypto.decode_request(mx_bytes, aes_key_s, aes_iv_s)

    if req_json is None:
        print(f"[!] Protocol {protocol_id}: 復号失敗")
        k = aes_key_s if isinstance(aes_key_s, bytes) else b""
        i = aes_iv_s if isinstance(aes_iv_s, bytes) else b""
        return _mx_response({"Protocol": protocol_id}, k, i, protocol_id)

    # 公式クライアントは 50000 以降、MX ヘッダ上の Protocol ID を難読化(XOR等)してくる場合がある。
    # 復号された JSON ペイロードの中にある真の Protocol ID で上書きディスパッチする。
    actual_protocol_id = req_json.get("Protocol", protocol_id)
    if actual_protocol_id != protocol_id:
        print(f"    [!] Outer Header Protocol ({protocol_id}) overridden by Inner JSON Protocol ({actual_protocol_id})")
        protocol_id = actual_protocol_id

    print(f"    [REQ] {json.dumps(req_json, ensure_ascii=False)[:300]}")

    effective_resp_key = aes_key_s if isinstance(aes_key_s, bytes) else b""
    effective_resp_iv = aes_iv_s if isinstance(aes_iv_s, bytes) else b""

    # ハンドラディスパッチ (ハンドラ内部ではAES鍵は使わない)
    resp_data = _dispatch(protocol_id, req_json, effective_resp_key, effective_resp_iv)

    # ── Debug: 1017 内の通貨値を確認 ─────────────────────────────
    if protocol_id == 1017:
        try:
            c_sync = resp_data.get("AccountCurrencySyncResponse", {})
            c_db = c_sync.get("AccountCurrencyDB", {})
            c_dict = c_db.get("CurrencyDict", {}) or {}
            print(
                f"[DBG1017] AP={c_dict.get('ActionPoint')} "
                f"Gold={c_dict.get('Gold')} Gem={c_dict.get('Gem')} "
                f"GemPaid={c_dict.get('GemPaid')} GemBonus={c_dict.get('GemBonus')}"
            )
        except Exception as e:
            print(f"[DBG1017] debug failed: {e}")

    # 1009の場合、セッションを確立 (ローカルサーバーなので_pending_keysをそのまま流用)
    if protocol_id == 1009:
        print(f"    [1009] Session successfully upgraded and preserved for account {resp_data.get('AccountId')}")

    print(f"    [RESP] {json.dumps(resp_data, ensure_ascii=False)[:300]}...")
    _har_log(protocol_id, PROTOCOL_NAMES.get(protocol_id, "Unknown"), req_json, resp_data)
    return _mx_response(resp_data, effective_resp_key, effective_resp_iv, protocol_id)


@app.route("/api/Queuing/Ping", methods=["GET"])
def queuing_ping():
    """GatewayController.cs の GET /api/Queuing/Ping に対応"""
    print("[Ping] GET /api/Queuing/Ping → Pong")
    return "Pong", 200


@app.route("/healthz", methods=["GET"])
def healthz():
    return "OK", 200


@app.errorhandler(404)
def not_found(e):
    """未実装エンドポイントへのアクセスを記録"""
    print(f"[404] {request.method} {request.path} (body={len(request.get_data())}B) from {request.remote_addr}")
    return Response("", status=404)


if __name__ == "__main__":
    print("=" * 55)
    print(" Blue Archive JP ローカルサーバー v2.0")
    print("=" * 55)

    # ゲームデータの存在確認・自動ダウンロード
    import data_manager
    data_manager.ensure_all()

    key_path = os.path.join(os.path.dirname(__file__), "private.pem")
    if os.path.exists(key_path):
        print("[OK] private.pem 読み込み済み")
    else:
        print("[WARN] private.pem なし")

    print(f"[OK] 登録プロトコル数: {len(PROTOCOL_NAMES)}")
    
    # DB初期化を強制
    database.get_conn()
    print(f"[OK] データベース初期化完了: {database._DB_PATH}")

    # HAR ログ初期化
    _init_har()
    print(f"[OK] リクエストログ: {_HAR_PATH}")

    # 古い +00:00 形式の通貨データをマイグレーション
    n = database.reset_currencies()
    if n:
        print(f"[MIGRATE] 通貨データ再生成: {n} アカウント")
    else:
        print("[MIGRATE] 通貨データ: 最新形式のため変換不要")

    # エシェロン CombatStyleIndex を 5→6 要素に修正
    try:
        import json as _json
        conn = database.get_conn()
        rows = conn.execute("SELECT id, data FROM echelons").fetchall()
        fixed = 0
        for row in rows:
            d = _json.loads(row["data"])
            csi = d.get("CombatStyleIndex", [])
            if len(csi) == 5:
                d["CombatStyleIndex"] = csi + [0]
                conn.execute("UPDATE echelons SET data = ? WHERE id = ?", (_json.dumps(d), row["id"]))
                fixed += 1
        if fixed:
            conn.commit()
            print(f"[MIGRATE] エシェロン CombatStyleIndex 修正: {fixed} 件")
    except Exception as e:
        print(f"[MIGRATE] エシェロン修正エラー: {e}")

    # カフェ CafeRank / ProductionDB 修正
    # (CafeRank=1 だと CafeProductionExcel にエントリがなく GetMultipliedProductionValues2 がクラッシュする)
    try:
        import json as _json
        conn = database.get_conn()
        rows = conn.execute("SELECT cafe_server_id, data FROM cafes").fetchall()
        fixed = 0
        for row in rows:
            d = _json.loads(row["data"])
            changed = False
            # CafeRank を 10 に統一
            if d.get("CafeRank", 1) != 10:
                d["CafeRank"] = 10
                changed = True
            # ProductionDB は null に統一 (_normalize_cafe_db が起動時に再構築)
            if d.get("ProductionDB") is not None:
                d["ProductionDB"] = None
                changed = True
            if changed:
                conn.execute("UPDATE cafes SET data = ? WHERE cafe_server_id = ?",
                             (_json.dumps(d), row["cafe_server_id"]))
                fixed += 1
        if fixed:
            conn.commit()
            print(f"[MIGRATE] カフェ CafeRank/ProductionDB 修正: {fixed} 件")
    except Exception as e:
        print(f"[MIGRATE] カフェ修正エラー: {e}")

    # 出席履歴マイグレーション: 不正フォーマット削除 + AttendedDay キーを 1ベースに統一
    # DailyRewards は "1"〜"10" の 1ベースキー。AttendedDay も同じ形式に揃える必要がある。
    # - 旧フォーマット (Step/RewardDate/AccountServerId) → 削除
    # - AttendedDay キーが 0ベース (str(step) == key) → 1ベース (str(step+1)) に変換
    # 出席履歴マイグレーション: 複数行→1行 (book単位) に統合
    # 旧方式: 1日分ずつ別行に保存してマージ → 新方式: 1 book = 1行 (step=0)
    try:
        import json as _json
        conn = database.get_conn()
        rows = conn.execute("SELECT account_id, book_unique_id, step, data FROM attendance_history").fetchall()
        # book 単位でグループ化
        books: dict = {}  # (account_id, book_id) → {day_key: ts, ...}
        for row in rows:
            key = (row["account_id"], row["book_unique_id"])
            if key not in books:
                books[key] = {}
            d = _json.loads(row["data"])
            attended = d.get("AttendedDay", {})
            if attended:
                books[key].update(attended)
            else:
                # 旧フォーマット互換
                step_val = d.get("Step", row["step"])
                reward_date = d.get("RewardDate")
                if reward_date and step_val is not None:
                    books[key][str(step_val)] = reward_date
        # 複数行を持つ book を1行に統合
        fixed = 0
        for (acc_id, book_id), attended_day in books.items():
            row_count = sum(1 for r in rows if r["account_id"] == acc_id and r["book_unique_id"] == book_id)
            if row_count > 1 or any(
                "Step" in _json.loads(r["data"]) or "RewardDate" in _json.loads(r["data"])
                for r in rows if r["account_id"] == acc_id and r["book_unique_id"] == book_id
            ):
                database.upsert_attendance_book(acc_id, book_id, attended_day)
                fixed += 1
        if fixed:
            print(f"[MIGRATE] 出席履歴を統合: {fixed} book")
    except Exception as e:
        print(f"[MIGRATE] 出席履歴統合エラー: {e}")

    # カフェ CafeVisitCharacterDBs 不正フォーマット修正マイグレーション
    # 公式形式: 通常訪問 → {"UniqueId": N} / チケット召喚 → {"UniqueId": N, "ServerId": M}
    # ServerId は召喚時のみ存在するため必須ではない。UniqueId の存在のみチェックする。
    try:
        import json as _json
        conn = database.get_conn()
        rows = conn.execute("SELECT cafe_server_id, data FROM cafes").fetchall()
        fixed = 0
        for row in rows:
            d = _json.loads(row["data"])
            visit_chars = d.get("CafeVisitCharacterDBs", {})
            if not isinstance(visit_chars, dict):
                d["CafeVisitCharacterDBs"] = {}
                d["IsNew"] = False
                conn.execute("UPDATE cafes SET data = ? WHERE cafe_server_id = ?",
                             (_json.dumps(d), row["cafe_server_id"]))
                fixed += 1
                continue
            # UniqueId が int で存在しないエントリのみ不正とみなす
            bad = any(
                not isinstance(v, dict) or not isinstance(v.get("UniqueId"), int)
                for v in visit_chars.values()
            )
            if bad and visit_chars:
                d["CafeVisitCharacterDBs"] = {}
                d["IsNew"] = False
                conn.execute("UPDATE cafes SET data = ? WHERE cafe_server_id = ?",
                             (_json.dumps(d), row["cafe_server_id"]))
                fixed += 1
        if fixed:
            conn.commit()
            print(f"[MIGRATE] カフェ CafeVisitCharacterDBs 不正エントリクリア: {fixed} 件")
    except Exception as e:
        print(f"[MIGRATE] カフェ CafeVisitCharacterDBs 修正エラー: {e}")

    # アリーナ SeasonRecord (配列→削除) マイグレーション
    try:
        import json as _json
        conn = database.get_conn()
        rows = conn.execute("SELECT account_id, data FROM arena").fetchall()
        fixed = 0
        for row in rows:
            d = _json.loads(row["data"])
            if "SeasonRecord" in d:
                del d["SeasonRecord"]
                conn.execute("UPDATE arena SET data = ? WHERE account_id = ?", (_json.dumps(d), row["account_id"]))
                fixed += 1
        if fixed:
            conn.commit()
            print(f"[MIGRATE] アリーナ SeasonRecord 削除: {fixed} 件")
    except Exception as e:
        print(f"[MIGRATE] アリーナ修正エラー: {e}")

    # メール ParcelInfos の BasisPoint フォーマット修正
    # Multiplier/Probability が整数のままになっているメールを {"rawValue": N} 形式に変換
    try:
        conn = database.get_conn()
        rows = conn.execute("SELECT mail_id, data FROM mails").fetchall()
        fixed = 0
        for row in rows:
            d = _json.loads(row["data"])
            changed = False
            for p in d.get("ParcelInfos", []) + d.get("RemainParcelInfos", []):
                for field in ("Multiplier", "Probability"):
                    if isinstance(p.get(field), (int, float)):
                        p[field] = {"rawValue": int(p[field])}
                        changed = True
                key = p.get("Key", {})
                if isinstance(key.get("Type"), str):
                    # "Currency" → 2 などへの変換
                    _type_map = {"Currency": 2, "Item": 4, "Equipment": 3, "Character": 1}
                    key["Type"] = _type_map.get(key["Type"], key["Type"])
                    changed = True
            if changed:
                conn.execute("UPDATE mails SET data = ? WHERE mail_id = ?",
                             (_json.dumps(d), row["mail_id"]))
                fixed += 1
        if fixed:
            conn.commit()
            print(f"[MIGRATE] メール BasisPoint フォーマット修正: {fixed} 件")
    except Exception as e:
        print(f"[MIGRATE] メール修正エラー: {e}")

    # メール受取状態リセット
    # サーバー起動ごとに全メールを未受取に戻す (プライベートサーバー用)
    try:
        conn = database.get_conn()
        result = conn.execute("UPDATE mails SET received = 0 WHERE received = 1")
        conn.commit()
        if result.rowcount:
            print(f"[MIGRATE] メール受取リセット: {result.rowcount} 件")
    except Exception as e:
        print(f"[MIGRATE] メール受取リセットエラー: {e}")

    # コマンドシステム起動
    import commands
    commands.start_console()
    print("\n[OK] コマンドシステム起動 — 'help' でコマンド一覧を表示")
    print("起動: http://0.0.0.0:5000\n")
    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)
