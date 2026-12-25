"""handlers/mail.py - メールプロトコルのハンドラ群"""

from models import now_ticks
import db as database

PROTOCOL_MAIL_LIST    = 7000
PROTOCOL_MAIL_CHECK   = 7001
PROTOCOL_MAIL_RECEIVE = 7002
PROTOCOL_MAIL_LIST_V2 = 7003


def _resp_base():
    return {
        "ServerTimeTicks": now_ticks(),
        "MissionProgressDBs": [],
        "EventMissionProgressDBDict": {},
    }


def handle_mail_list(req: dict, account_id: int) -> dict:
    """Protocol 7000 - Mail_List

    IsReadMail=false → 未受取メールのみ返す
    IsReadMail=true  → 受取済みメールを返す
    """
    is_read = req.get("IsReadMail", False)
    mails = database.get_mails(account_id)
    if is_read:
        filtered = [m for m in mails if m.get("IsReceived")]
    else:
        filtered = [m for m in mails if not m.get("IsReceived")]
    unreceived_count = len([m for m in mails if not m.get("IsReceived")])
    r = _resp_base()
    r["MailDBs"] = filtered
    r["MailCountDct"] = {"System": unreceived_count}
    return r


def handle_mail_check(req: dict, account_id: int) -> dict:
    """Protocol 7001 - Mail_Check: 未読の確認だけ"""
    r = _resp_base()
    r["MailCountDct"] = {}
    return r


def handle_mail_receive(req: dict, account_id: int) -> dict:
    """Protocol 7002 - Mail_Receive: メール受け取り"""
    # CurrencyType Id → CurrencyDict キー名
    # CurrencyTypes enum (dump.cs より):
    #   1=Gold, 2=GemPaid, 3=GemBonus, 4=Gem, 5=ActionPoint, ...
    _CURRENCY_ID_MAP = {
        1: "Gold",
        2: "GemPaid",
        3: "GemBonus",
        4: "Gem",
        5: "ActionPoint",
        6: "AcademyTicket",
        7: "ArenaTicket",
        8: "RaidTicket",
    }
    _BP = lambda v: {"rawValue": v}

    mail_server_ids = req.get("MailServerIds", [])
    all_parcels = []

    # MailServerIds: [0] は「全件受け取り」のセンチネル値
    # クライアントは常に [0] を送るため、0 が含まれる場合は全未受取メールを処理する
    if not mail_server_ids or 0 in mail_server_ids:
        all_mails = database.get_mails(account_id)
        actual_ids = [m["MailServerId"] for m in all_mails if not m.get("IsReceived")]
        mail_server_ids = actual_ids if actual_ids else mail_server_ids

    for mid in mail_server_ids:
        mail = database.receive_mail(account_id, mid)
        if mail:
            all_parcels.extend(mail.get("ParcelInfos", []))

    # ── 報酬付与 ───────────────────────────────────────────────────
    currency = database.get_currency(account_id)
    cd = currency.setdefault("CurrencyDict", {})
    item_dbs = {}  # {str(serverId): itemDB}

    for parcel in all_parcels:
        key   = parcel.get("Key", {})
        ptype = key.get("Type")
        pid   = key.get("Id")
        amt   = parcel.get("Amount", 0)

        if ptype == 2:  # Currency
            cname = _CURRENCY_ID_MAP.get(pid, "GemBonus")
            cd[cname] = cd.get(cname, 0) + amt
        elif ptype == 4:  # Item
            item = database.add_or_update_item(account_id, pid, amt)
            sid  = str(item.get("ServerId", 0))
            item_dbs[sid] = {
                "Type":       4,
                "ServerId":   item.get("ServerId", 0),
                "UniqueId":   pid,
                "StackCount": item.get("StackCount", 0),
            }

    # Gem は GemPaid + GemBonus の合計を常に同期
    cd["Gem"] = cd.get("GemPaid", 0) + cd.get("GemBonus", 0)
    database.update_currency(account_id, currency)
    currency = database.get_currency(account_id)

    # ── DisplaySequence 構築 ───────────────────────────────────────
    display = []
    for parcel in all_parcels:
        display.append({
            "Key":         parcel.get("Key"),
            "Amount":      parcel.get("Amount", 0),
            "Multiplier":  _BP(10000),
            "Probability": _BP(10000),
        })

    return {
        "MailServerIds":  mail_server_ids,
        "ParcelResultDB": {
            "AccountCurrencyDB": currency,
            "ItemDBs":           item_dbs,
            "DisplaySequence":   display,
            "ParcelForMission":  display,
        },
        "BattlePassInfoDBs":    [],
        "ServerTimeTicks":      now_ticks(),
        "ServerNotification":   8,
    }


def handle_mail_list_v2(req: dict, account_id: int) -> dict:
    """Protocol 7003 - Mail_ListV2: ページネーション対応メール一覧

    受け取り後のリフレッシュで呼ばれる。IsReadMail=false なら未受取のみ返す。
    """
    is_read = req.get("IsReadMail", False)
    mails = database.get_mails(account_id)
    if is_read:
        filtered = mails
    else:
        filtered = [m for m in mails if not m.get("IsReceived")]
    r = _resp_base()
    r["MailDBs"] = filtered
    r["MailCountDct"] = {"System": len([m for m in mails if not m.get("IsReceived")])}
    return r


HANDLERS = {
    PROTOCOL_MAIL_LIST:    handle_mail_list,
    PROTOCOL_MAIL_CHECK:   handle_mail_check,
    PROTOCOL_MAIL_RECEIVE: handle_mail_receive,
    PROTOCOL_MAIL_LIST_V2: handle_mail_list_v2,
}
