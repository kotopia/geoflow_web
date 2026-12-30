"""Transactional reconciliation. Never infer a settlement from an amount or name."""

import json
from datetime import timedelta
from collections import Counter, defaultdict
from types import SimpleNamespace
from django.db import connections, transaction
from django.http import Http404

from ..finance_clobe import codes, inspect_records, save_snapshot
from ..finance_import_views_v5 import _commit_preview
from ..finance_settlement import save_direct, source_record
from . import clobe, clobe_pull, clobe_audit, clobe_recovery


def remember(cur, org, kind, key, local, fp):
    cur.execute(
        """INSERT INTO fin.clobe_sources(org_id,kind,remote_key,local_id,fingerprint)
                   VALUES (%s,%s,%s,%s,%s)""",
        [org, kind, key, local, fp],
    )


def match_invoice(cur, org, item, types):
    # Clobe id may be an approval number. Do not assume every ID is one.
    p = item["payload"]
    cur.execute(
        """SELECT id::text,is_deleted,status,written_date,invoice_type,total_amount,
                     supply_amount,vat_amount,source_partner_biz_no
        FROM fin.tax_invoices WHERE my_org_unit_id=%s AND
        lower(replace(approval_no,'-',''))=lower(replace(%s,'-',''))""",
        [org, item["remote"]],
    )
    hits = cur.fetchall()
    if not hits:
        if item.get("existing") and p.get("approval_no"):
            cur.execute(
                "SELECT approval_no FROM fin.tax_invoices WHERE id=%s AND my_org_unit_id=%s",
                [item["existing"], org],
            )
            if cur.fetchone()[0]:
                item["warning"] = "다른 승인번호"
        return
    uid, deleted, status, day, direction, total, supply, vat, partner = hits[0]
    if (
        len(hits) != 1
        or deleted
        or status == types["cancelled"]
        or (str(day), direction, total, supply, vat)
        != (
            item["day"],
            p["invoice_type"],
            item["amount"],
            p["supply_amount"],
            p["vat_amount"],
        )
        or (partner and clobe.digits(partner) != p["source_partner_biz_no"])
        or item.get("existing", uid) != uid
        or item["warning"] not in ("", "기존 동액 내역 확인")
    ):
        item["warning"] = "승인번호 충돌"
    else:
        item.update(existing=uid, warning="")


def reconcile(cur, alias, org, company, items, report):
    types = codes(alias)
    inspect_records(cur, org, items, types)
    cur.execute(
        "SELECT kind,remote_key,local_id::text,fingerprint FROM fin.clobe_sources WHERE org_id=%s",
        [org],
    )
    known = {(k, r): (uid, fp) for k, r, uid, fp in cur.fetchall()}
    owners = {(k, v[0]): key for (k, key), v in known.items() if k != "link"}
    cur.execute(
        """SELECT transaction_id::text,company_id,account_id,bank_id
                   FROM fin.clobe_bank_snapshot WHERE org_id=%s""",
        [org],
    )
    snapshots = {
        uid: (co, f"{account}/{tid}") for uid, co, account, tid in cur.fetchall()
    }
    remote = {(co, key): uid for uid, (co, key) in snapshots.items()}
    accepted = []
    for x in items:
        kind, key = x["kind"], x["remote"]
        if not x["bank"]:
            match_invoice(cur, org, x, types)
        uid = x.get("existing")
        previous = known.get((kind, key))
        if (
            x["warning"]
            or (previous and previous != (uid, x["payload"]["fingerprint"]))
            or (uid and owners.get((kind, uid), key) != key)
            or (
                x["bank"]
                and (
                    snapshots.get(uid, (company, key)) != (company, key)
                    or remote.get((company, key), uid) != uid
                )
            )
        ):
            clobe_pull.hold(
                report,
                "duplicates",
                "기존 자료 대조 필요",
                kind=x["kind"],
                raw=x["raw"],
            )
            continue
        accepted.append(x)
    used = Counter((x["bank"], x["existing"]) for x in accepted if x.get("existing"))
    ambiguous = [x for x in accepted if used[x["bank"], x.get("existing")] > 1]
    if ambiguous:
        for x in ambiguous:
            clobe_pull.hold(
                report,
                "duplicates",
                "기존 자료 대조 필요",
                kind=x["kind"],
                raw=x["raw"],
            )
        accepted = [x for x in accepted if used[x["bank"], x.get("existing")] <= 1]
    request = SimpleNamespace(POST={}, user=SimpleNamespace(username="clobe-sync"))
    for bank, table in [(False, "tax_invoices"), (True, "transactions")]:
        new = [x for x in accepted if x["bank"] == bank and not x.get("existing")]
        if not new:
            continue
        preview = dict(
            import_type="transaction" if bank else "invoice",
            rows=new,
            global_org_id=org,
        )
        created, errors, batch, _ = _commit_preview(
            alias, preview, {x["index"] for x in new}, request, source="clobe"
        )
        if errors or created != len(new):
            raise ValueError
        cur.execute(
            f"SELECT import_fingerprint,id::text FROM fin.{table} WHERE my_org_unit_id=%s AND import_batch_id=%s",
            [org, batch],
        )
        saved = dict(cur.fetchall())
        for x in new:
            x["existing"] = saved[x["payload"]["fingerprint"]]
        report["bank" if bank else "invoice"] += created
    banks = defaultdict(list)
    for x in accepted:
        if (x["kind"], x["remote"]) not in known:
            remember(
                cur,
                org,
                x["kind"],
                x["remote"],
                x["existing"],
                x["payload"]["fingerprint"],
            )
        if x["bank"]:
            hit = dict(x["raw"])
            if len(x["labels"]) > 1:
                hit.update(labelId=None, categoryId=None)
            save_snapshot(cur, org, x["existing"], dict(company=company), hit)
            banks[str(hit["transactionId"])].append(x)
    report["existing"] = len(accepted) - report["bank"] - report["invoice"]
    verified = {}
    old_links = {uid for (k, _), (uid, _) in known.items() if k == "link"}
    for inv in (x for x in accepted if not x["bank"]):
        try:
            with transaction.atomic(using=alias):
                links = clobe_pull.pairs(inv, banks)
                if not links:
                    if inv["existing"] in old_links:
                        clobe_pull.hold(
                            report,
                            "settlements",
                            "기존 연결 원본 해제",
                            kind=inv["kind"],
                            raw=inv["raw"],
                        )
                    continue
                added = settle(cur, alias, org, inv, links, known)
            verified[inv["existing"]] = (len(links), sum(v for _, v in links))
            report["links"] += added
        except clobe_pull.Review as exc:
            clobe_pull.hold(
                report, "settlements", str(exc), kind=inv["kind"], raw=inv["raw"]
            )
        except (ValueError, TypeError, KeyError, AttributeError, Http404):
            clobe_pull.hold(
                report,
                "settlements",
                "기존 정산·귀속 충돌 또는 금액 형식",
                kind=inv["kind"],
                raw=inv["raw"],
            )
    return accepted, types, verified


def settle(cur, alias, org, inv, links, known):
    iid = inv["existing"]
    expected = {b["existing"]: v for b, v in links}
    cur.execute(
        "SELECT transaction_id::text,amount FROM fin.invoice_bank_links WHERE invoice_id=%s",
        [iid],
    )
    existing = dict(cur.fetchall())
    if any(expected.get(t) != v for t, v in existing.items()):
        raise ValueError
    added = 0
    for bank, value in links:
        tid = bank["existing"]
        key = clobe.key(inv["kind"], inv["remote"], bank["remote"])
        fp = clobe.key(iid, tid, value)
        previous = known.get(("link", key))
        if previous and (previous != (iid, fp) or tid not in existing):
            raise ValueError
        if tid not in existing:
            cur.execute(
                "SELECT 1 FROM fin.confirmed_links WHERE invoice_id=%s OR transaction_id=%s",
                [iid, tid],
            )
            if cur.fetchone():
                raise ValueError
            invoice = source_record(cur, "invoice", iid, True)
            tx = source_record(cur, "transaction", tid, True)
            if (
                str(invoice["my_org_unit_id"]) != org
                or tx["split"]
                or tx["office_common"]
                or any(
                    tx[k] and invoice[k] and tx[k] != invoice[k]
                    for k in ("contract_id", "partner_id")
                )
            ):
                raise ValueError
            save_direct(
                cur,
                alias,
                "invoice",
                iid,
                dict(
                    candidate="direct:" + tid,
                    version=invoice["updated_at"].isoformat(),
                    other_version=tx["updated_at"].isoformat(),
                    amount=str(value),
                ),
                propagate=False,
            )
            added += 1
        if not previous:
            remember(cur, org, "link", key, iid, fp)
    return added


def post(
    alias,
    org,
    biz,
    company,
    records,
    first,
    last,
    *,
    apply=False,
    prior=(),
    register=False,
    retry=None,
):
    report = Counter(bank=0, invoice=0, links=0, existing=0, review=0)
    with transaction.atomic(using=alias), connections[alias].cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='5s'")
        cur.execute("SELECT biz_no FROM ops.my_org_units WHERE id=%s FOR UPDATE", [org])
        if clobe.digits(cur.fetchone()[0]) != biz:
            raise ValueError
        cur.execute(
            """INSERT INTO fin.clobe_sync AS s(org_id,company_id,report)
          VALUES(%s,%s,'{}') ON CONFLICT(org_id) DO UPDATE SET checked_at=clock_timestamp()
          WHERE s.company_id=excluded.company_id""",
            [org, company],
        )
        if not cur.rowcount:
            raise ValueError
        if any(
            k != "bank"
            or not first - timedelta(days=clobe_recovery.LOOKBACK)
            <= clobe_pull.local_time(r["transactionAt"]).date()
            < first
            or not clobe_recovery.relevant(r, clobe_recovery.references(records))
            for k, r in prior
        ):
            raise ValueError("invalid prior transaction")
        combined = [*records, *prior]
        accounts, report["accounts"] = clobe_recovery.discover(
            cur, org, company, combined, register
        )

        def prepare(stats):
            items = clobe_pull.prepare(
                combined,
                org,
                biz,
                accounts,
                first - timedelta(days=clobe_recovery.LOOKBACK) if prior else first,
                last,
                stats,
            )
            return items

        items = prepare(report)
        cur.execute(
            """LOCK TABLE fin.tax_invoices,fin.transactions,fin.invoice_bank_links,
                       fin.allocations IN SHARE ROW EXCLUSIVE MODE"""
        )
        accepted, types, verified = reconcile(cur, alias, org, company, items, report)
        period = [x for x in accepted if x["day"] >= str(first)]
        report["prior"] = len(accepted) - len(period)
        report["comparison"], report["invalid"] = clobe_audit.compare(
            cur, org, records, period, types, verified
        )
        if apply:
            # Replay the identical remote snapshot without committing a second write.
            with transaction.atomic(using=alias):
                again = Counter()
                second = prepare(again)
                replay, _, checks = reconcile(cur, alias, org, company, second, again)
                if (
                    any(again[k] for k in ("bank", "invoice", "links"))
                    or {(x["kind"], x["remote"], x["existing"]) for x in accepted}
                    != {(x["kind"], x["remote"], x["existing"]) for x in replay}
                    or checks != verified
                    or report["review"] != again["review"]
                ):
                    raise ValueError("unstable replay")
                transaction.set_rollback(True, using=alias)
            report["replayed"] = True
        if retry:
            if report["review"] or report["invalid"]:
                raise ValueError("원본 또는 연결 근거를 다시 확인하세요.")
            cur.execute(
                "UPDATE fin.clobe_sync SET report=%s,checked_at=%s WHERE org_id=%s",
                [json.dumps(retry[0]), retry[1], org],
            )
            return dict(report)
        cur.execute(
            "UPDATE fin.clobe_sync SET report=%s WHERE org_id=%s",
            [json.dumps(dict(report, start=str(first), end=str(last))), org],
        )
        if not apply:
            transaction.set_rollback(True, using=alias)
    return dict(report)
