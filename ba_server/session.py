"""
session.py - セッションキー管理 & Yostar認証

Yostar の OAuth フローをモックし、ローカル DB と紐付けます。
YostarUID → AccountServerId のマッピングを管理します。
"""

import uuid
import time
from typing import Optional


# ─────────────────────────────────────────────
#  オンメモリ セッションストア
# ─────────────────────────────────────────────
# { MxToken(str) -> {"account_id": int, "yostar_uid": str, "expires": float} }
_sessions: dict = {}


def generate_session(account_id: int, yostar_uid: str = "") -> dict:
    """
    新しいセッションキーを発行する。
    戻り値は AccountCheckYostarResponse.SessionKey 形式の dict。
    """
    token = str(uuid.uuid4()).replace("-", "")
    expires = time.time() + 86400 * 7  # 7日間有効
    _sessions[token] = {
        "account_id": account_id,
        "yostar_uid": yostar_uid,
        "expires": expires,
    }
    return {
        "AccountServerId": account_id,
        "MxToken": token,
    }


def validate_session(session_key: Optional[dict]) -> Optional[int]:
    """
    セッションキーを検証し、有効なら account_id を返す。
    """
    if not session_key:
        return None
    token = session_key.get("MxToken") or session_key.get("mx_session_key")
    if not token:
        return None
    entry = _sessions.get(token)
    if not entry:
        return None
    if entry["expires"] < time.time():
        del _sessions[token]
        return None
    return entry["account_id"]


# ─────────────────────────────────────────────
#  Yostar 認証ストア    
# ─────────────────────────────────────────────
# { yostar_uid(str) -> account_id(int) }
_yostar_to_account: dict = {}


def link_yostar(yostar_uid: str, account_id: int):
    _yostar_to_account[str(yostar_uid)] = account_id


def get_account_by_yostar(yostar_uid: str) -> Optional[int]:
    return _yostar_to_account.get(str(yostar_uid))
