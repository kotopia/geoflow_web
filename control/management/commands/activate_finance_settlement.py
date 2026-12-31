"""Back up finance tenants and apply the reviewed settlement and ledger migrations."""
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction
from django.db.migrations.executor import MigrationExecutor

from control.management.commands.activate_saved_filters import backup_central
from control.models import GroupDBConfig
from control.services.tenant_db_secret_resolver import resolve_tenant_db_password
from control.tenant_migration_context import allow_tenant_provisioning_migrations
from geoflow_ops.finance_pages_v4 import balance_totals

TARGET = ("webgisapp", "0059_finance_settlement")
LEDGER = ("webgisapp", "0062_ledger_attribution")
TOOLS = ("webgisapp", "0064_ledger_tools")
BUDGETS = ("webgisapp", "0066_contract_budgets")
CATEGORIES = ("webgisapp", "0068_finance_categories")
DIRECT = ("webgisapp", "0070_finance_direct_links")
SYNC = ("webgisapp", "0084_clobe_sync")
ESTIMATES = ("webgisapp", "0086_estimates")
MEMOS = ("webgisapp", "0082_clobe_memos")
CLOBE = ("webgisapp", "0080_clobe_review")
GROUPS = ("webgisapp", "0078_contract_settlement")
CARD_NUMBER = ("webgisapp", "0076_finance_card_number")
ACCOUNT_ALIASES = ("webgisapp", "0074_finance_account_card_alias")
INVOICE_SOURCE = ("webgisapp", "0072_invoice_source_fields")
FINANCE_BASE = ("webgisapp", "0034_finance_account_card_trash")


def registered_tenants():
    central = settings.CENTRAL_DB_ALIAS
    central_db = connections[central].settings_dict
    targets = []
    aliases = {central, "default"}
    for cfg in GroupDBConfig.objects.using(central).filter(group__status="active").order_by("group_id"):
        alias = str(cfg.db_alias or "").strip()
        if alias == central:
            continue
        if not alias or alias in aliases or cfg.db_name == central_db["NAME"]:
            raise CommandError("Ambiguous finance tenant identity")
        aliases.add(alias)
        db = dict(central_db, ENGINE="django.contrib.gis.db.backends.postgis", NAME=cfg.db_name,
                  HOST=cfg.db_host, PORT=cfg.db_port, USER=cfg.db_user,
                  PASSWORD=resolve_tenant_db_password(cfg.db_password), CONN_MAX_AGE=0,
                  OPTIONS=dict(central_db.get("OPTIONS", {}), sslmode="require"))
        if alias in connections.settings:
            connections[alias].close()
            del connections[alias]
        connections.settings[alias] = db
        conn = connections[alias]
        with conn.cursor() as cur:
            cur.execute("""SELECT current_database(),to_regclass('ctr.contracts'),to_regclass('prj.projects'),
                           to_regclass('hr.employee_profile'),to_regclass('ops.settings_nodes')""")
            db_name, *markers = cur.fetchone()
            if db_name != cfg.db_name or (any(markers) and not all(markers)):
                raise CommandError("Incomplete tenant schema or database identity mismatch")
            if all(markers):
                targets.append(conn)
    if not targets:
        raise CommandError("No finance tenant databases identified")
    return targets


def forward_plan(executor, target=TARGET):
    applied = executor.recorder.applied_migrations()
    if FINANCE_BASE not in applied:
        raise CommandError("Tenant is missing the finance base migration")
    if target in applied:
        return []
    plan = executor.migration_plan([target])
    if [(m.app_label, m.name, backwards) for m, backwards in plan] != [(*target, False)]:
        raise CommandError("Finance activation requires a separate migration")
    return plan


def verify(connection):
    if TARGET not in MigrationExecutor(connection).recorder.applied_migrations():
        raise CommandError("Finance migration was not recorded")
    with connection.cursor() as cur:
        for query in (
            "SELECT installment FROM fin.claims LIMIT 0",
            "SELECT holder,attachment_id FROM fin.accounts LIMIT 0",
            "SELECT custodian,settlement_account_id,attachment_id FROM fin.cards LIMIT 0",
            "SELECT bill_attachment_id,statement_attachment_id FROM fin.payment_requests LIMIT 0",
            "SELECT contents,issued_at,submitted_at FROM fin.claim_documents LIMIT 0",
            "SELECT invoice_id,claim_id FROM fin.issued_invoice_links LIMIT 0",
        ):
            cur.execute(query)
    balance_totals(connection.alias)


def verify_ledger(connection):
    from geoflow_ops.finance_pages_v2 import _rows
    from geoflow_ops.services.ledger_reporting import annual_ledger, category_rules
    from geoflow_ops.views_finance import _semantic_code

    if LEDGER not in MigrationExecutor(connection).recorder.applied_migrations():
        raise CommandError("Ledger migration was not recorded")
    if TOOLS not in MigrationExecutor(connection).recorder.applied_migrations():
        return
    alias = connection.alias
    with connection.cursor() as cur:
        cur.execute("SELECT pattern, direction FROM fin.ledger_rules LIMIT 0")
    if DIRECT not in MigrationExecutor(connection).recorder.applied_migrations():
        return  # The list query needs the direct-link table. Run it after activation.
    rows = _rows(alias, "ledger")[3]
    annual_ledger(rows, category_rules(alias), None, "office",
                  _semantic_code(alias, "finance.value.transaction_type.in", "in"),
                  _semantic_code(alias, "finance.value.transaction_type.out", "out"))


def verify_tools(connection):
    if TOOLS not in MigrationExecutor(connection).recorder.applied_migrations():
        raise CommandError("Ledger tools migration was not recorded")
    verify_ledger(connection)


def verify_budgets(connection):
    if BUDGETS not in MigrationExecutor(connection).recorder.applied_migrations():
        raise CommandError("Budget migration was not recorded")
    with connection.cursor() as cur:
        cur.execute("SELECT contract_id, supply, amounts, revision FROM fin.contract_budgets LIMIT 0")


def verify_categories(connection):
    if CATEGORIES not in MigrationExecutor(connection).recorder.applied_migrations():
        raise CommandError("Finance category migration was not recorded")
    with connection.cursor() as cur:
        cur.execute("""SELECT count(*) FROM ops.settings_nodes r
            JOIN ops.settings_nodes v ON v.parent_id=r.id AND v.node_type='value' AND v.active
            LEFT JOIN fin.category_detail d ON d.category_id=v.id
            LEFT JOIN ops.settings_nodes g ON g.parent_id=r.id AND g.node_type='group' AND g.name=d.group_name
            WHERE r.field_ref='finance.transaction_category' AND g.id IS NULL""")
        if cur.fetchone()[0]:
            raise CommandError("Unassigned finance categories")


def verify_direct(connection):
    from geoflow_ops.finance_pages_v2 import _rows

    if DIRECT not in MigrationExecutor(connection).recorder.applied_migrations():
        raise CommandError("Direct finance links migration was not recorded")
    with connection.cursor() as cur:
        cur.execute("SELECT invoice_id,transaction_id,amount FROM fin.invoice_bank_links LIMIT 0")
    _rows(connection.alias, "invoices")
    verify_ledger(connection)


def verify_sync(connection):
    with connection.cursor() as cur:
        cur.execute("SELECT org_id,company_id,report,checked_at FROM fin.clobe_sync LIMIT 0")
        cur.execute("SELECT org_id,kind,remote_key,local_id,fingerprint FROM fin.clobe_sources LIMIT 0")


def verify_memos(connection):
    with connection.cursor() as cur:
        cur.execute("SELECT source_memo FROM fin.clobe_observations LIMIT 0")
        cur.execute("SELECT org_id,transaction_id,company_id,account_id,bank_id,label_id,category_id,is_unclassified,source_memo,read_at FROM fin.clobe_bank_snapshot LIMIT 0")


def verify_clobe(connection):
    with connection.cursor() as cur:
        cur.execute("SELECT org_id, category_id, label FROM fin.clobe_labels LIMIT 0")
        cur.execute("SELECT transaction_id, source_at, evidence FROM fin.clobe_observations LIMIT 0")


def verify_groups(connection):
    with connection.cursor() as cur:
        cur.execute("SELECT id, revision FROM fin.settlement_groups LIMIT 0")
        cur.execute("SELECT group_id FROM fin.settlement_members LIMIT 0")


def verify_card_number(connection):
    with connection.cursor() as cur:
        cur.execute("SELECT number_ciphertext FROM fin.cards LIMIT 0")


def verify_account_aliases(connection):
    with connection.cursor() as cur:
        cur.execute("SELECT display_alias FROM fin.accounts LIMIT 0")
        cur.execute("SELECT display_alias FROM fin.cards LIMIT 0")


def verify_invoice_source(connection):
    with connection.cursor() as cur:
        cur.execute("SELECT source_item_name,source_note FROM fin.tax_invoices LIMIT 0")


def verify_estimates(connection):
    from geoflow_ops.models import Estimate, EstimateRevision

    if ESTIMATES not in MigrationExecutor(connection).recorder.applied_migrations():
        raise CommandError("Estimate migration was not recorded")
    with connection.cursor() as cur:
        for model in (Estimate, EstimateRevision):
            fields = ", ".join(connection.ops.quote_name(f.column) for f in model._meta.fields)
            cur.execute(f"SELECT {fields} FROM {model._meta.db_table} LIMIT 0")


class Command(BaseCommand):
    help = "Check active tenant finance schemas. Apply the approved finance migrations with per-tenant backups."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--backup-dir")

    def handle(self, *args, **options):
        tenants = registered_tenants()
        self.activate(tenants, TARGET, verify, options)
        self.activate(tenants, LEDGER, verify_ledger, options)
        if options["apply"] or all(LEDGER in MigrationExecutor(c).recorder.applied_migrations() for c in tenants):
            self.activate(tenants, TOOLS, verify_tools, options)
            if all(TOOLS in MigrationExecutor(c).recorder.applied_migrations() for c in tenants):
                self.activate(tenants, BUDGETS, verify_budgets, options)
                if all(BUDGETS in MigrationExecutor(c).recorder.applied_migrations() for c in tenants):
                    self.activate(tenants, CATEGORIES, verify_categories, options)
                    if all(CATEGORIES in MigrationExecutor(c).recorder.applied_migrations() for c in tenants):
                        self.activate(tenants, DIRECT, verify_direct, options)
                        if all(DIRECT in MigrationExecutor(c).recorder.applied_migrations() for c in tenants):
                            self.activate(tenants, INVOICE_SOURCE, verify_invoice_source, options)
                            if all(INVOICE_SOURCE in MigrationExecutor(c).recorder.applied_migrations() for c in tenants):
                                self.activate(tenants, ACCOUNT_ALIASES, verify_account_aliases, options)
        if all(ACCOUNT_ALIASES in MigrationExecutor(c).recorder.applied_migrations() for c in tenants):
            self.activate(tenants, CARD_NUMBER, verify_card_number, options)
        if all(CARD_NUMBER in MigrationExecutor(c).recorder.applied_migrations() for c in tenants):
            self.activate(tenants, GROUPS, verify_groups, options)
        if all(GROUPS in MigrationExecutor(c).recorder.applied_migrations() for c in tenants):
            self.activate(tenants, CLOBE, verify_clobe, options)
        if all(CLOBE in MigrationExecutor(c).recorder.applied_migrations() for c in tenants):
            self.activate(tenants, MEMOS, verify_memos, options)
        if all(MEMOS in MigrationExecutor(c).recorder.applied_migrations() for c in tenants):
            self.activate(tenants, SYNC, verify_sync, options)
        if all(SYNC in MigrationExecutor(c).recorder.applied_migrations() for c in tenants):
            self.activate(tenants, ESTIMATES, verify_estimates, options)

    def activate(self, tenants, target, verify_schema, options):
        version = target[1].split("_")[0]
        pending = []
        for connection in tenants:
            if forward_plan(MigrationExecutor(connection), target):
                pending.append(connection)
            else:
                verify_schema(connection)
        self.stdout.write(f"finance_{version}_tenants={len(tenants)} pending={len(pending)}")
        if not options["apply"]:
            return
        if pending and not options["backup_dir"]:
            raise CommandError("Private backup directory required")
        for index, connection in enumerate(pending):
            directory = Path(options["backup_dir"]) / f"{version}-tenant-{index+1}"
            backup = backup_central(connection, directory)
            backup.rename(directory / f"before-finance-{version}.dump")
        for connection in pending:
            alias = connection.alias
            with transaction.atomic(using=alias), allow_tenant_provisioning_migrations(alias), connection.cursor() as cur:
                cur.execute("SET LOCAL lock_timeout='10s'")
                cur.execute("SET LOCAL statement_timeout='120s'")
                cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"finance-settlement-{version}"])
                executor = MigrationExecutor(connection)
                plan = forward_plan(executor, target)
                if plan:
                    executor.migrate([target], plan=plan)
                verify_schema(connection)
        self.stdout.write(f"finance_{version}_verified={len(tenants)}")
