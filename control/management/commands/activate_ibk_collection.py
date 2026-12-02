"""Apply the IBK table migration to one explicitly named tenant database."""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction
from django.db.migrations.executor import MigrationExecutor

from control.management.commands.repair_qgis_flow_dip import _django_tenant_alias
from control.models import GroupDBConfig
from control.tenant_migration_context import allow_tenant_provisioning_migrations


class Command(BaseCommand):
    help = "Verify the registered tenant and migrate only its IBK configuration table."

    def add_arguments(self, parser):
        parser.add_argument("--database-name", required=True)

    def handle(self, *args, **options):
        central = settings.CENTRAL_DB_ALIAS
        name = options["database_name"]
        config = GroupDBConfig.objects.using(central).get(db_name=name, group__status="active")
        if name == connections[central].settings_dict["NAME"] or config.db_alias in {central, "default"}:
            raise CommandError("Central database is not an IBK collection target.")
        target = ("webgisapp", "0061_ibk_collection")
        with _django_tenant_alias(config) as alias:
            with transaction.atomic(using=alias), allow_tenant_provisioning_migrations(alias), connections[alias].cursor() as cur:
                cur.execute("SET LOCAL lock_timeout='5s'")
                cur.execute("SELECT pg_advisory_xact_lock(hashtext('finance-ibk-0061'))")
                executor = MigrationExecutor(connections[alias])
                if target not in executor.recorder.applied_migrations():
                    plan = executor.migration_plan([target])
                    if any(back or (migration.operations and (migration.app_label, migration.name) != target)
                           for migration, back in plan):
                        raise CommandError("Additional nonempty migration pending; stopped before writes.")
                    executor.migrate([target], plan=plan)
                cur.execute("SELECT account_id,credentials,status FROM fin.ibk_collection LIMIT 0")
        self.stdout.write(str(config.group_id))
