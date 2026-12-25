"""
yostar.py - Yostar OAuth モックエンドポイント

実際の api-yostar.com の認証に相当するエンドポイントをローカルで提供します。
クライアントのリクエストを受け取り、固定または任意のUID/Tokenを返します。

使用するには hosts ファイルまたは DNS で以下をリダイレクトしてください:
  api-yostar.com  →  127.0.0.1
  api.yostar.com  →  127.0.0.1

このモジュールは main.py の Flask アプリに Blueprint として統合されます。
"""

import uuid
from flask import Blueprint, request, jsonify

yostar_bp = Blueprint("yostar", __name__)

# ─────────────────────────────────────────────
#  トークンストア  { uid: current_token }
#  Quick Login はこの辞書でトークンを再利用します。
# ─────────────────────────────────────────────
_token_store: dict = {}

# ─────────────────────────────────────────────
#  Yostar モックエンドポイント
#
# クライアントが api-yostar.com に送るリクエストの代替。
# 実際のYostarサーバーの認証を完全にバイパスします。
# ─────────────────────────────────────────────

@yostar_bp.route("/api/yostar/user/login", methods=["POST"])
@yostar_bp.route("/authentication", methods=["POST"])  
def yostar_login():
    """
    Yostar ログイン (メールアドレス + ワンタイムコード) のモック。
    実際には送られてきたメールアドレスからUIDを生成して返します。
    """
    data = request.get_json(silent=True) or request.form.to_dict()
    email = data.get("email", data.get("Email", "user@local.example"))
    
    # メールアドレスから UUID 的なUIDを決定論的に生成
    yostar_uid = str(uuid.uuid5(uuid.NAMESPACE_DNS, email.lower()))
    yostar_token = str(uuid.uuid4()).replace("-", "")
    _token_store[yostar_uid] = yostar_token  # Quick Login 用に保存
    
    print(f"[Yostar Mock] Login: email={email} → uid={yostar_uid}")
    
    return jsonify({
        "resultCode": "00",
        "uid": yostar_uid,
        "token": yostar_token,
        "email": email,
    })


@yostar_bp.route("/api/yostar/user/loginPasswd", methods=["POST"])
def yostar_login_password():
    """Yostar パスワードログイン モック"""
    return yostar_login()


@yostar_bp.route("/api/yostar/user/sendCode", methods=["POST"])
@yostar_bp.route("/sendVerifyCode", methods=["POST"])
def yostar_send_code():
    """
    Yostar ワンタイムコード送信モック。
    実際にはメールを送りませんが、成功レスポンスを返します。
    """
    data = request.get_json(silent=True) or {}
    email = data.get("email", "")
    print(f"[Yostar Mock] SendCode: email={email} (code skipped)")
    return jsonify({"resultCode": "00"})


@yostar_bp.route("/api/yostar/user/verifyCode", methods=["POST"])
@yostar_bp.route("/verifyCode", methods=["POST"])
def yostar_verify_code():
    """
    Yostar コード認証モック。
    任意のコードを受け入れます。
    """
    data = request.get_json(silent=True) or {}
    email = data.get("email", "user@local.example")
    yostar_uid = str(uuid.uuid5(uuid.NAMESPACE_DNS, email.lower()))
    yostar_token = str(uuid.uuid4()).replace("-", "")
    
    print(f"[Yostar Mock] VerifyCode: email={email} → uid={yostar_uid}")
    
    return jsonify({
        "resultCode": "00",
        "uid": yostar_uid,
        "token": yostar_token,
    })


@yostar_bp.route("/api/yostar/terms/update", methods=["GET", "POST"])
@yostar_bp.route("/api/yostar/privacy/update", methods=["GET", "POST"])
def yostar_terms():
    """利用規約チェック モック"""
    return jsonify({"resultCode": "00", "updateFlg": False})


@yostar_bp.route("/api/yostar/user/info", methods=["GET", "POST"])
def yostar_user_info():
    """ユーザー情報取得 モック"""
    uid = request.args.get("uid", request.form.get("uid", "12345"))
    return jsonify({
        "resultCode": "00",
        "uid": uid,
        "birth": "2000-01-01",
        "isAdult": True,
    })


@yostar_bp.route("/api/yostar/setting/guest", methods=["POST"])
def yostar_guest():
    """
    ゲストアカウント作成モック。
    ランダムなUIDを発行します。
    """
    yostar_uid = str(uuid.uuid4())
    yostar_token = str(uuid.uuid4()).replace("-", "")
    print(f"[Yostar Mock] Guest account created: uid={yostar_uid}")
    return jsonify({
        "resultCode": "00",
        "uid": yostar_uid,
        "token": yostar_token,
    })


@yostar_bp.route("/user/quick-login", methods=["POST"])
@yostar_bp.route("/api/yostar/user/quick-login", methods=["POST"])
def yostar_quick_login():
    """
    Quick Login モック。
    クライアントが既存の uid + token を送ってきた場合に新しい token を発行します。
    トークンの有効性は検証せず (ローカルサーバーなので) 常に成功を返します。
    uid が未知の場合はゲストとして新規発行します。
    """
    data = request.get_json(silent=True) or request.form.to_dict()
    uid   = data.get("uid",   data.get("UID", ""))
    token = data.get("token", data.get("Token", ""))

    if not uid:
        # uid 未指定はゲスト扱い
        uid = str(uuid.uuid4())

    # 新しいトークンを発行して保存
    new_token = str(uuid.uuid4()).replace("-", "")
    _token_store[uid] = new_token

    print(f"[Yostar Mock] QuickLogin: uid={uid[:8]}... → new_token={new_token[:8]}...")

    return jsonify({
        "resultCode": "00",
        "uid": uid,
        "token": new_token,
    })


# Catch-all for any other Yostar API paths
@yostar_bp.route("/api/yostar/<path:subpath>", methods=["GET", "POST"])
def yostar_catchall(subpath):
    print(f"[Yostar Mock] Unknown endpoint: /api/yostar/{subpath}")
    return jsonify({"resultCode": "00"})
