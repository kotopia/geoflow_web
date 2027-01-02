"""Apply only the approved 0088 to the already-enabled company tenant."""
import hashlib
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.migrations.executor import MigrationExecutor
from control.management.commands.activate_company_overview import (
    tenant_connection, verify_schema, activation_stage,
)
from control.management.commands.activate_saved_filters import backup_central
from control.tenant_migration_context import allow_tenant_provisioning_migrations
from geoflow_ops.services.company_overview import enabled

TARGET = ('webgisapp', '0088_company_asset')
DEPENDENCY = ('webgisapp', '0050_company_workspace_details')
REVIEWED_BLOB = '89c0a76843bdc9f265ebe197dc0b8bc917353359'


def forward_plan(executor):
    applied = executor.recorder.applied_migrations()
    if DEPENDENCY not in applied:
        raise CommandError('company_assets_requires_0050')
    if TARGET in applied:
        return []
    plan = executor.migration_plan([TARGET])
    if [(m.app_label, m.name, backwards) for m, backwards in plan] != [(*TARGET, False)]:
        raise CommandError('company_assets_unexpected_plan')
    return plan


def verify(connection):
    verify_schema(connection)
    from geoflow_ops.company_models import CompanyAsset
    with connection.cursor() as cursor:
        columns = ','.join(connection.ops.quote_name(f.column) for f in CompanyAsset._meta.local_fields)
        cursor.execute(f'SELECT {columns} FROM {CompanyAsset._meta.db_table} LIMIT 0')
    if TARGET not in MigrationExecutor(connection).recorder.applied_migrations():
        raise CommandError('company_assets_migration_not_recorded')
    with connection.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_indexes WHERE schemaname='ops' AND tablename='company_asset' AND indexname='company_asset_identifier'")
        if not cur.fetchone():
            raise CommandError('company_assets_number_index_missing')


class Command(BaseCommand):
    help = 'Read-only 0088 preflight; --apply requires the approved private backup.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--verify', action='store_true')
        parser.add_argument('--backup-dir')

    def handle(self, *args, **options):
        source = (Path(__file__).resolve().parents[3] / 'geoflow_ops/migrations/0088_company_asset.py').read_bytes()
        blob = hashlib.sha1(b'blob ' + str(len(source)).encode() + b'\0' + source).hexdigest()
        if blob != REVIEWED_BLOB:
            raise CommandError('company_assets_unreviewed_migration')
        with activation_stage('assets_0088'):
            connection = tenant_connection()
            if connection.vendor != 'postgresql' or not enabled(connection.alias):
                raise CommandError('company_assets_requires_enabled_postgres_tenant')
            executor = MigrationExecutor(connection)
            executor.loader.check_consistent_history(connection)
            plan = forward_plan(executor)
            self.stdout.write(f'company_assets_eligible_tenants=1 pending={len(plan)}')
            if options['verify']:
                verify(connection)
                self.stdout.write('company_assets_schema_verified=yes')
                return
            if not options['apply']:
                return
            if plan:
                if not options.get('backup_dir'):
                    raise CommandError('company_assets_private_backup_required')
                backup = backup_central(connection, options['backup_dir'])
                backup.rename(backup.with_name('tenant-before-company-assets.dump'))
                self.stdout.write('company_assets_private_backup_verified=yes')
            alias = connection.alias
            with allow_tenant_provisioning_migrations(alias), transaction.atomic(using=alias), connection.cursor() as cur:
                cur.execute("SET LOCAL lock_timeout='10s'")
                cur.execute("SET LOCAL statement_timeout='120s'")
                cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ['geoflow-company-0088'])
                executor = MigrationExecutor(connection)
                executor.loader.check_consistent_history(connection)
                locked_plan = forward_plan(executor)
                if locked_plan and not plan:
                    raise CommandError("company_assets_plan_changed")
                if locked_plan:
                    executor.migrate([TARGET], plan=locked_plan)
                verify(connection)
            self.stdout.write('company_assets_schema_activated=yes')
