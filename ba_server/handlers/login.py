"""
handlers/login.py - ログインフロー関連ハンドラ (プリセッション / 静的)

セッション確立前に使われるプロトコルと、
セッションを必要としない静的レスポンスのみを扱う。

アカウント依存のハンドラ (1002/1003/1005/1006/1017) は
handlers/account.py に移管済み。
"""

import base64
import secrets
import string

from models import now_ticks


# ─────────────────────────────────────────────
#  Proto 50000 - Queuing_GetCryptoKeys
# ─────────────────────────────────────────────

# dumps/1774067871484_res_proto50000.json から抽出した固定値
_SERVER_SEED = (
    "NjliZTIwOWZtejg2NXI2OnpGMFNTaTI2MyovcUZjYj1LYXtkL0I3eTZ7dXQoVDw4MHJyOTFEWUIuRCtu"
    "N20zNmEpXWI0RFU9QkEub2tyQmo5XjZHak4+WzFSZ0JGNC0wbXZRYWxjL3c3Y05aPTdZdUdyZysqI1Vq"
    "TXg1TFs8eXg6TjdpSH01diZeOk1iJmU6LS4oQ0d2UFdKLzRtdVNCTU0paFVIY3Q0PW0jelN4bGgwPCsr"
    "eUBpU1MyPjJkZyZKRW94d25jbThbPmdDaUcvT2pjS0xdTXdTPzVUM31zZXNrWEpzUChVIWYtMlZecVJH"
    "N1Q2NkteNFJ4eG52LklFXVlDK2RGIXR2S1c3Vmc4NE1QOlsqa1YvK2NNTkYvMm14Ons6ayVjdStFV2to"
    "Mj1pN2VlaDRRNEUhVyg6QFU8PEFCcXRUSDhUeURwclk4MWtTMSgqJkFyd0JSZWtRUzFeNnhqdEJwa09W"
    "TWslTXFiLXk1UyhlaTQxaih1enZHSFBVLSUmKHo4QyFjTC5hKV0hempdQmUpdkxIdVhvfVpDNTZkN0db"
    "RDZkcF4pb240YUJGV0JXclhMNFQrXik5QThrVzZRVlFRSFNAKFN1VEo6SS90JDA9dU96KGdPTzMxUzVH"
    "RlBqVVQ9Y1pkPWNeZkA+a1l3LjxUT1hSdWQjKi1DZFpFbD1oVSY1eDhCTVhPZyY9V3tpMWEyeyhxXSlP"
    "Vzg+ZzM2TzFzQmMzTm0rbSZAUltUYW9vLih1KF41cyg/R1pzZ2laJGNeOHM3RiorN01FRD8oXm1dVEBs"
    "NG02Skc5YWtYeDEuTHhxcEJjazFvRDREYSs3NFU9WXdVM2l2RWdOQzJwME40aU08S0xGT0A8bHlMPTZp"
    "RX0hbEAkakBRaiN7bm1CLl1LV2E8bV0xNU90NFdjSGdpQjkkVyRGWlUvdS9Da1YuN213Q11Od3I5bE9P"
    "Qm9TeFIzZDQ3RW9IVHU1NTZzbEI9dzYqbjpXMi5WbUBbfWw9QjE9MlM8U2VSMEhscmZOXk52U1lQVW5s"
    "NHB0Wk9KMl45IXE6L1koIUFlKmhDTWk+V3dJP0MlZ0A9Z0ZeanI+UUxJczdZJko/TmNybXRCb1VvKzd3"
    "cVc8VXtYL0JjMnlkMU9pZz5EIWZzR2M1VTdXJnJubjI8PkxNTUttRy9nVkxIQCF5cU1mc2ZwTkd4OEk4"
    "c0dBMndBLj5JTk8kaXBeb1QhYis5VGEqbVNndGNVIThJMGlBMEQ1YjhHKHkxLmNnbiU5bmdUNks1UStH"
    "SXJxK2ZeNj9sUXQrdSE4bE1CbSpaVyE1SVptdlI9LS5xeUwuMEFARjV4RUF4WW52dX0kSkBSUU57ZSpX"
    "XWtKb1tebnchVVNDUWtvKEhyXVZlM0E+aDdidG0yJUNGNW5HP0U4NWNkIXleNkhjc08pVXptYzV2NGs1"
    "K20pXUZobCs3PEUvLlZ5VlMjY0B3SmwlNGV6R09kLnNJQ2ZzamouKCtaR09NV0ZNNFQxUSoxd05ITD5C"
    "NWZITTAxXUlldF1eL2x6Y1MpKC51cEJ4JDNCWm1ATEgh"
)


def handle_queuing_get_ticket(req: dict) -> dict:
    """Proto 50000 - EnterTicket のみランダム生成、ServerSeed は固定値"""
    return {
        "Protocol": 50000,
        "EnterTicket": base64.b64encode(secrets.token_bytes(32)).decode(),
        "TicketSequence": 696809749,
        "AllowedSequence": 696830273,
        "RequiredSecondsPerUser": 0.0,
        "Birth": "",
        "ServerSeed": _SERVER_SEED,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


# ─────────────────────────────────────────────
#  Proto 3 - NetworkTimeSync (セッション不要)
# ─────────────────────────────────────────────
def handle_network_time_sync(req: dict) -> dict:
    """Proto 3 - NetworkTimeSyncResponse を動的生成。
    EchoSendTick はサーバー側の現在時刻 ticks を返す。
    ClientTimeWatch.lastSyncedServerTimeInTick = EchoSendTick となるため、
    0 を返すと UITop.RefreshCurrency のガード条件が発動して通貨が空表示になる。"""
    t = now_ticks()
    return {"Protocol": 3, "ResultState": 1, "ReceiveTick": t, "EchoSendTick": t, "ServerTimeTicks": t}


# ─────────────────────────────────────────────
#  Proto 37000/37001 - ProofToken (セッションあり)
# ─────────────────────────────────────────────
def handle_proof_token_request(req: dict, account_id: int) -> dict:
    """Proto 37000 - ランダムなチャレンジ問題を返す"""
    import session as session_store
    alphabet = string.ascii_uppercase + string.digits
    question = "".join(secrets.choice(alphabet) for _ in range(26))
    return {
        "Protocol": 37000,
        "Hint": secrets.randbelow(2**53),
        "Question": question,
        "SessionKey": session_store.generate_session(account_id, ""),
        "AccountId": account_id,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


def handle_proof_token_submit(req: dict, account_id: int) -> dict:
    """Proto 37001 - トークン検証結果 (常に成功)"""
    import session as session_store
    return {
        "Protocol": 37001,
        "SessionKey": session_store.generate_session(account_id, ""),
        "AccountId": account_id,
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }


# ─────────────────────────────────────────────
#  Proto 9002 - AttendanceReward (セッション不要)
# ─────────────────────────────────────────────
def handle_attendance_reward(req: dict) -> dict:
    """Protocol 9002 - 出席ボーナス。最小レスポンス"""
    return {
        "Protocol": 9002,
        "AttendanceBookRewards": [],
        "AttendanceHistoryDBs": [],
        "ServerTimeTicks": now_ticks(),
        "ServerNotification": 8,
    }
