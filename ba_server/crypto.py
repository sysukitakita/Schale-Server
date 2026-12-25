"""
crypto.py - Blue Archive JP版 パケット暗号化/復号化モジュール

日本版クライアント (BestHTTP / YostarSDK) との通信に使用する暗号化レイヤー。
ba_proxy.py の解析結果を元に実装。

通信フロー:
  1. 初回鍵交換 (Protocol 50001):
     clientXOR → GZIP → RSA-OAEP(SHA1) → JSON with ClientGeneratedKey/IV
  2. 一般APIパケット:
     REQUEST:  multipart[mx] → 10B header → XOR(0xD9) → decompress GZIP → AES-128-CBC → JSON
     RESPONSE: JSON → AES-128-CBC → GZIP → XOR(0xD9) → 4B len prefix → 10B header → HTTP body
"""

import json
import zlib
import struct
import base64
import os
from typing import Optional, Tuple

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding as rsa_padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.backends import default_backend


# ─────────────────────────────────────────────
#  RSA鍵の読み込み
# ─────────────────────────────────────────────
_KEY_DIR = os.path.dirname(os.path.abspath(__file__))

def _load_key(filename: str):
    path = os.path.join(_KEY_DIR, filename)
    with open(path, "rb") as f:
        return f.read()

try:
    _private_key_pem = _load_key("private.pem")
    PRIVATE_KEY = serialization.load_pem_private_key(_private_key_pem, password=None)
    PRIVATE_KEY_PEM = _private_key_pem
except FileNotFoundError:
    PRIVATE_KEY = None
    PRIVATE_KEY_PEM = None
    print("[WARN] private.pem not found — RSA signing disabled.")


# ─────────────────────────────────────────────
#  ユーティリティ
# ─────────────────────────────────────────────
_mpeg2_table: list = []

def _crc32_mpeg2(data: bytes) -> int:
    """MPEG-2 CRC32 (poly=0x04C11DB7)"""
    global _mpeg2_table
    if not _mpeg2_table:
        poly = 0x04C11DB7
        for i in range(256):
            c = i << 24
            for _ in range(8):
                c = (c << 1) ^ poly if c & 0x80000000 else c << 1
            _mpeg2_table.append(c & 0xFFFFFFFF)
    crc = 0
    for b in data:
        crc = _mpeg2_table[((crc >> 24) ^ b) & 0xFF] ^ (crc << 8)
    return crc & 0xFFFFFFFF


def _xor(data: bytes, key: bytes) -> bytes:
    return bytes([data[i] ^ key[i % len(key)] for i in range(len(data))])


def _pkcs7_pad(data: bytes, block_size: int = 16) -> bytes:
    pad = block_size - (len(data) % block_size)
    return data + bytes([pad] * pad)


def _pkcs7_unpad(data: bytes) -> bytes:
    if not data:
        return data
    pad = data[-1]
    if 0 < pad <= 16 and len(data) >= pad and all(x == pad for x in data[-pad:]):
        return data[:-pad]
    return data


# ─────────────────────────────────────────────
#  RSA 署名
# ─────────────────────────────────────────────
def rsa_sign(data: bytes) -> Optional[bytes]:
    """PRIVATE_KEY で data を PKCS1v15/SHA1 で署名する"""
    if PRIVATE_KEY is None:
        return None
    return PRIVATE_KEY.sign(data, rsa_padding.PKCS1v15(), hashes.SHA1())


def rsa_decrypt_oaep(ciphertext: bytes) -> bytes:
    """PRIVATE_KEY で RSA-OAEP(SHA1) 復号"""
    if PRIVATE_KEY is None:
        raise RuntimeError("private.pem not loaded")
    return PRIVATE_KEY.decrypt(
        ciphertext,
        rsa_padding.OAEP(
            mgf=rsa_padding.MGF1(hashes.SHA1()),
            algorithm=hashes.SHA1(),
            label=None,
        ),
    )


def rsa_decrypt_handshake(ciphertext: bytes) -> bytes:
    """PRIVATE_KEY で 50001 ハンドシェイクを復号する。

    2048/4096-bit のどちらでも動作するよう、秘密鍵長に応じた暗号文を受け付け、
    クライアント実装差を吸収するため複数の一般的な RSA パディングを順に試す。
    """
    if PRIVATE_KEY is None:
        raise RuntimeError("private.pem not loaded")

    padding_candidates = [
        rsa_padding.OAEP(
            mgf=rsa_padding.MGF1(hashes.SHA1()),
            algorithm=hashes.SHA1(),
            label=None,
        ),
        rsa_padding.OAEP(
            mgf=rsa_padding.MGF1(hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
        rsa_padding.PKCS1v15(),
    ]
    last_error: Exception | None = None
    for padding in padding_candidates:
        try:
            return PRIVATE_KEY.decrypt(ciphertext, padding)
        except ValueError as exc:
            last_error = exc
    raise ValueError("RSA handshake decryption failed") from last_error


# ─────────────────────────────────────────────
#  初回鍵交換 (Protocol 50001) のパース
# ─────────────────────────────────────────────
def parse_handshake_packet(raw: bytes) -> Optional[dict]:
    """
    mx.datのバイナリから ClientGeneratedKey/IV を抽出する。
    Protocol 50001 (RSA鍵交換) パケット専用。
    戻り値: {"ClientGeneratedKey": str, "ClientGeneratedIV": str} or None
    """
    if len(raw) < 293:
        return None
    h, p = raw[:10], raw[10:]
    # XOR キーの回復: p[4..7] ^ GZIPマジックバイト
    xor_key = bytes([p[4] ^ 0x1F, p[5] ^ 0x8B, p[6] ^ 0x08, p[7] ^ 0x00])
    try:
        dec_gzip = zlib.decompress(_xor(p, xor_key)[4:], 31)
        expected_ciphertext_length = (
            PRIVATE_KEY.key_size // 8 if PRIVATE_KEY is not None else None
        )
        if (
            expected_ciphertext_length is not None
            and len(dec_gzip) != expected_ciphertext_length
        ):
            return None
        msg = rsa_decrypt_handshake(dec_gzip)
        js = json.loads(msg.decode("utf-8"))
        return js  # {"ClientGeneratedKey": "...", "ClientGeneratedIV": "..."}
    except Exception as e:
        print(f"[crypto] parse_handshake_packet error: {e}")
        return None


# ─────────────────────────────────────────────
#  一般 API パケット (Protocol != 50001) の復号
# ─────────────────────────────────────────────
def decode_request(raw: bytes, aes_key: bytes, aes_iv: bytes) -> Optional[dict]:
    """
    mx.dat バイナリ全体 (10Bヘッダー含む) を受け取り、
    AES-128-CBC で復号して JSON dict を返す。
    """
    try:
        h = raw[:10]
        p = raw[10:]
        kl = h[8]
        il = h[9]

        payload_raw = p[kl + il:]  # AES/IV トークンをスキップ

        # XOR 0xD9 → undo XOR
        dec_xor = bytes([x ^ 0xD9 for x in payload_raw])

        # 4バイトペイロード長をスキップして GZIP 解凍
        payload_len = struct.unpack("<I", dec_xor[:4])[0]
        gzip_data = dec_xor[4:]
        dec_gzip = zlib.decompress(gzip_data, 31)

        # AES-128-CBC 復号
        cipher = Cipher(
            algorithms.AES(aes_key), modes.CBC(aes_iv), backend=default_backend()
        )
        decryptor = cipher.decryptor()
        plain = decryptor.update(dec_gzip) + decryptor.finalize()
        plain = _pkcs7_unpad(plain)

        return json.loads(plain.decode("utf-8"))
    except Exception as e:
        print(f"[crypto] decode_request error: {e}")
        return None


# ─────────────────────────────────────────────
#  レスポンス エンコード
# ─────────────────────────────────────────────
def encode_response(response_dict: dict, aes_key: bytes, aes_iv: bytes, protocol_id: int) -> bytes:
    """
    レスポンス dict を JP版の mx.dat バイナリにエンコードして返す。
    """
    # JSON シリアライズ
    json_bytes = json.dumps(response_dict, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    # 鍵未確立の場合は平文をそのまま返す（またはエラー）
    if not aes_key or not aes_iv:
        return json_bytes

    # PKCS7 パディング → AES-128-CBC 暗号化
    # ※公式サーバーのレスポンスは MX ヘッダーや GZIP, XOR などの複雑な構造を持たず、
    # 単純に「JSONをAES暗号化してBase64にするだけ」の形式である
    padded = _pkcs7_pad(json_bytes, 16)
    cipher = Cipher(
        algorithms.AES(aes_key), modes.CBC(aes_iv), backend=default_backend()
    )
    encryptor = cipher.encryptor()
    enc_aes = encryptor.update(padded) + encryptor.finalize()

    return enc_aes


# ─────────────────────────────────────────────
#  multipart/form-data パーサ
# ─────────────────────────────────────────────
def extract_mx_from_multipart(body: bytes) -> Optional[bytes]:
    """
    multipart/form-data の body から 'mx' または 'packet' フィールドを取り出す。
    より堅牢な実装。
    """
    if not body:
        return None

    # フィールド名の候補 ('mx' が優先)
    field_names = [b'name="mx"', b'name="packet"']
    target_field = None
    for name in field_names:
        if name in body:
            target_field = name
            break
            
    if not target_field:
        return None

    try:
        # 境界線を見つける: 最初の '--' から始まる
        start_bound = body.find(b"--")
        if start_bound == -1:
            return None
        # 境界線自体の終端 (\r\n まで)
        end_of_bound = body.find(b"\r\n", start_bound)
        if end_of_bound == -1:
            return None
        boundary = body[start_bound : end_of_bound]

        # ターゲットフィールドのヘッダーの終わりを探す
        field_pos = body.find(target_field)
        header_end = body.find(b"\r\n\r\n", field_pos)
        if header_end == -1:
            return None
        data_start = header_end + 4

        # データの終わりを探す (次の境界線)
        # 境界線は通常 \r\n--boundary or \r\n--boundary--
        next_bound = body.find(b"\r\n" + boundary, data_start)
        if next_bound == -1:
            # \r\n がない場合や、最後の場合
            next_bound = body.find(boundary, data_start)

        if next_bound == -1:
            return None

        mx = body[data_start:next_bound]
        # data_start から next_bound までのデータを取り出す
        return mx if len(mx) >= 10 else None
    except Exception as e:
        print(f"[crypto] extract_mx error: {e}")
        return None


def get_protocol_id(mx_bytes: bytes) -> int:
    """mx.dat ヘッダーからプロトコルIDを読み取る"""
    if len(mx_bytes) < 8:
        return 0
    return struct.unpack("<I", mx_bytes[4:8])[0]
