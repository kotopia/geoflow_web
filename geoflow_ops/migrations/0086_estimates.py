"""Tenant-only, additive. No pre-contract rows are inferred from existing contracts."""

from django.db import migrations

SQL = """
CREATE TABLE ctr.estimate_rates (
    id uuid PRIMARY KEY,
    group_id uuid NOT NULL,
    author_id uuid NOT NULL,
    org_id uuid NOT NULL REFERENCES ops.my_org_units(id),
    rate_year int NOT NULL CHECK(rate_year BETWEEN 1900 AND 2200),
    prices jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX estimate_rate_scope ON ctr.estimate_rates(group_id,author_id,org_id,rate_year DESC,created_at DESC);
CREATE TABLE ctr.estimates (
    id uuid PRIMARY KEY,
    group_id uuid NOT NULL,
    author_id uuid NOT NULL,
    org_id uuid NOT NULL REFERENCES ops.my_org_units(id),
    inputs jsonb NOT NULL,
    result jsonb NOT NULL,
    revision int NOT NULL DEFAULT 1,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX estimate_scope ON ctr.estimates(group_id,author_id,org_id,updated_at DESC);
"""


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0085_merge_clobe_sync")]
    operations = [
        migrations.RunSQL(
            SQL, reverse_sql="DROP TABLE ctr.estimates; DROP TABLE ctr.estimate_rates;"
        )
    ]
