"""Recover identifiable source rows without making name or amount based links."""

from collections import Counter, defaultdict
from datetime import date, timedelta
import json
import re
from . import clobe, clobe_mcp, clobe_pull as pull

LOOKBACK = 90


def references(records):
    refs = set()
    for kind, row in records:
        if kind == "bank":
            continue
        matches = row.get("matchedTransactions")
        if not isinstance(matches, list):
            continue
        for match in matches:
            if not isinstance(match, dict):
                continue
            tid = match.get("transactionId") or match.get("bankTransactionId")
            if tid and str(tid).isdigit():
                refs.add((str(tid), str(match.get("accountId") or "")))
    return refs


def relevant(row, refs):
    tid = str(row.get("transactionId"))
    return (tid, "") in refs or (tid, str(row.get("accountId"))) in refs


def history(query, company, records, first):
    refs = references(records)
    for kind, row in records:
        if kind == "bank":
            tid = str(row.get("transactionId"))
            refs.discard((tid, ""))
            refs.discard((tid, str(row.get("accountId"))))
    end = first - timedelta(days=1)
    limit = first - timedelta(days=LOOKBACK)
    found = []
    while refs and end >= limit:
        start = max(limit, end - timedelta(days=27))
        rows = [
            r for r in clobe_mcp.pages(query, company, start, end) if relevant(r, refs)
        ]
        for row in rows:
            if not start <= pull.local_time(row["transactionAt"]).date() <= end:
                raise clobe_mcp.Unavailable
            tid = str(row["transactionId"])
            refs.discard((tid, ""))
            refs.discard((tid, str(row["accountId"])))
            found.append(("bank", row))
        end = start - timedelta(days=1)
    return found


def discover(cur, org, company, records, create):
    # Protect against concurrent account creation, deleted accounts and identity drift.
    cur.execute("LOCK TABLE fin.accounts IN SHARE ROW EXCLUSIVE MODE")
    cur.execute(
        "SELECT id::text,account_number,active AND NOT is_deleted FROM fin.accounts WHERE my_org_unit_id=%s",
        [org],
    )
    local = defaultdict(list)
    for uid, number, active in cur.fetchall():
        local[clobe.digits(number)].append((uid, active))
    cur.execute(
        """SELECT DISTINCT s.account_id,t.account_id::text FROM fin.clobe_bank_snapshot s
        JOIN fin.transactions t ON t.id=s.transaction_id
        WHERE s.org_id=%s AND s.company_id=%s AND t.my_org_unit_id=s.org_id""",
        [org, company],
    )
    bound = defaultdict(set)
    reverse = defaultdict(set)
    for remote, uid in cur.fetchall():
        bound[remote].add(uid)
        reverse[uid].add(remote)
    identities = defaultdict(set)
    numbers = defaultdict(set)
    for kind, r in records:
        if kind != "bank":
            continue
        remote = r.get("accountId")
        number = str(r.get("accountNumber") or "").replace("-", "").replace(" ", "")
        name = str(r.get("bankName") or "").strip()
        if (
            type(remote) != int
            or remote <= 0
            or type(r.get("transactionId")) != int
            or r["transactionId"] <= 0
        ):
            continue
        identities[remote].add((number, name, str(r.get("currency") or "KRW")))
        numbers[number].add(remote)
    accounts = {}
    overview = []
    for remote, options in identities.items():
        if len(options) != 1:
            continue
        number, name, currency = next(iter(options))
        if (
            not re.fullmatch("[0-9]{7,24}", number)
            or len(numbers[number]) != 1
            or currency != "KRW"
        ):
            continue
        existing = local.get(number, [])
        state = "연결 보류"
        if (
            not existing
            and not bound[remote]
            and create
            and 0 < len(name) <= 100
            and not re.search(r"\d{7}", name)
        ):

            title = f"{name} · {number[-4:]}"
            cur.execute(
                """INSERT INTO fin.accounts(my_org_unit_id,bank_name,account_name,account_number,active)
               VALUES(%s,%s,%s,%s,true) RETURNING id::text""",
                [org, name, title, number],
            )
            existing = [(cur.fetchone()[0], True)]
            state = "신규 등록"
        if len(existing) == 1 and existing[0][1]:
            uid = existing[0][0]
            if bound[remote] <= {uid} and reverse[uid] <= {remote}:
                accounts[number] = [uid]
                if state != "신규 등록":
                    state = "연결"
        overview.append(
            dict(
                bank=re.sub(r"\d{5,}", "***", name[:100]),
                suffix=number[-4:],
                state=state,
            )
        )
    return accounts, overview


def retry_one(alias, org, biz, token, stamp):
    from django.db import connections, transaction
    from . import clobe_post

    with transaction.atomic(using=alias), connections[alias].cursor() as cur:
        cur.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s))", ["clobe:" + org])
        if not cur.fetchone()[0]:
            raise ValueError("자동 수집 중입니다. 잠시 후 다시 확인하세요.")
        cur.execute(
            "SELECT company_id,report::text,checked_at FROM fin.clobe_sync WHERE org_id=%s",
            [org],
        )
        state = cur.fetchone()
        if not state or not token:
            raise ValueError("최근 대조 결과를 다시 확인하세요.")

        expected, previous, checked = state
        report = json.loads(previous)
        entries = [
            e
            for e in report.get("pending", [])
            if e["token"] == token and not e.get("done")
        ]
        if len(entries) != 1 or stamp != checked.isoformat():
            raise ValueError("검토 항목이 변경되었습니다. 새로고침하세요.")
        first, last = date.fromisoformat(report["start"]), date.fromisoformat(
            report["end"]
        )
        with clobe_mcp.session(timeout=20) as q:
            company, rows = pull.fetch(q, biz, first, last, expected)
            target = [(k, r) for k, r in rows if pull.ticket(k, r) == token]
            if not target:
                raise ValueError("현재 원본이 없습니다. 다음 수집 결과를 확인하세요.")
            sample = Counter()
            pull.hold(sample, "source", kind=target[0][0], raw=target[0][1])
            if not sample.get("pending") or any(
                sample["pending"][0][k] != entries[0][k]
                for k in ("day", "title", "amount")
            ):
                raise ValueError("원본 정보가 변경되었습니다.")
            refs = references(target)
            selected = target + [
                (k, r) for k, r in rows if k == "bank" and relevant(r, refs)
            ]
            prior = history(q, company, selected, first)
        entries[0]["done"] = True
        report["retry_pending"] = True
        return clobe_post.post(
            alias,
            org,
            biz,
            company,
            selected,
            first,
            last,
            apply=True,
            prior=prior,
            register=False,
            retry=(report, checked),
        )
