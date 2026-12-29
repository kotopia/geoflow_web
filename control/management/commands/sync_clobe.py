"""Run a scoped, read-only Clobe pull. Only --apply commits to the local ledger."""

from datetime import date, datetime
import json

from django.core.management.base import BaseCommand, CommandError
from django.db import connections
from .activate_finance_settlement import registered_tenants
from geoflow_ops.services import (
    clobe,
    clobe_mcp,
    clobe_pull,
    clobe_post,
    clobe_recovery,
)


def target(scope):
    # An operator selects exactly one tenant, org and business number together.
    found = []
    for conn in registered_tenants():
        with conn.cursor() as cur:
            cur.execute("SELECT id::text,biz_no FROM ops.my_org_units")
            for org, biz in cur.fetchall():
                biz = clobe.digits(biz)
                if len(biz) == 10 and clobe.key(conn.alias, org, biz) == scope:
                    found.append((conn.alias, org, biz))
    if len(found) != 1:
        raise CommandError("clobe_scope_not_unique")
    return found[0]


def run(alias, org, biz, first, last, apply):
    with connections[alias].cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(hashtext(%s))", ["clobe:" + org])
        if not cur.fetchone()[0]:
            raise CommandError("clobe_busy")
        try:
            cur.execute("SELECT company_id FROM fin.clobe_sync WHERE org_id=%s", [org])
            previous = cur.fetchone()
            config = clobe_mcp.binding(alias, org)
            expected = (config or {}).get("company") or (previous and previous[0])
            with clobe_mcp.session(timeout=480) as query:
                company, records = clobe_pull.fetch(query, biz, first, last, expected)
                prior = clobe_recovery.history(query, company, records, first)
            return clobe_post.post(
                alias,
                org,
                biz,
                company,
                records,
                first,
                last,
                apply=apply,
                prior=prior,
                register=True,
            )
        finally:
            cur.execute("SELECT pg_advisory_unlock(hashtext(%s))", ["clobe:" + org])


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("--scope", required=True)
        parser.add_argument("--since", type=date.fromisoformat, required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **opts):
        stage = "scope"
        try:
            alias, org, biz = target(opts["scope"])
            first = opts["since"]
            last = datetime.now(clobe_pull.KST).date()
            if first > last:
                raise ValueError
            stage = "sync"
            report = run(alias, org, biz, first, last, opts["apply"])
        except Exception as exc:
            raise CommandError(f"clobe_{stage}_failed ({type(exc).__name__})") from None
        self.stdout.write(
            ("applied " if opts["apply"] else "dry-run ")
            + json.dumps({k: v for k, v in report.items() if isinstance(v, int)})
        )
