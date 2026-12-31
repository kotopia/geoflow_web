"""Tenant only. Keep historical snapshots on application rollback."""
from django.db import migrations

SQL = """
CREATE TABLE ctr.estimates (
    id uuid PRIMARY KEY,
    code text UNIQUE NOT NULL,
    name text NOT NULL,
    client_id uuid NOT NULL REFERENCES ctr.partners(id),
    org_unit_id uuid NOT NULL REFERENCES ops.my_org_units(id),
    sector text NOT NULL CHECK (sector IN ('public', 'private')),
    status text NOT NULL CHECK (status IN ('draft','submitted','negotiating','won','lost','hold','converted')),
    contract_id uuid UNIQUE REFERENCES ctr.contracts(id),
    history jsonb NOT NULL,
    updated_at timestamptz NOT NULL,
    CHECK ((status = 'converted') = (contract_id IS NOT NULL))
);
CREATE INDEX estimates_by_date ON ctr.estimates (updated_at DESC);
CREATE TABLE ctr.estimate_revisions (
    id uuid PRIMARY KEY,
    estimate_id uuid REFERENCES ctr.estimates(id),
    contract_id uuid REFERENCES ctr.contracts(id),
    kind text NOT NULL,
    seq integer NOT NULL CHECK (seq > 0),
    source_id uuid REFERENCES ctr.estimate_revisions(id),
    previous_id uuid REFERENCES ctr.estimate_revisions(id),
    snapshot jsonb NOT NULL,
    total numeric(14,0) NOT NULL CHECK (total > 0),
    created_by text NOT NULL,
    created_at timestamptz NOT NULL,
    issued_at timestamptz,
    submitted_at timestamptz,
    applied_at date,
    CHECK (submitted_at IS NULL OR issued_at IS NOT NULL),
    CHECK ((estimate_id IS NOT NULL AND contract_id IS NULL AND kind IN ('design','quote'))
        OR (contract_id IS NOT NULL AND estimate_id IS NULL AND kind IN ('base','change','kickoff'))),
    CHECK ((kind = 'change') = (previous_id IS NOT NULL)),
    CHECK (kind <> 'base' OR (seq = 1 AND applied_at IS NOT NULL)),
    CHECK (applied_at IS NULL OR kind IN ('base','change')),
    UNIQUE (estimate_id, kind, seq),
    UNIQUE (contract_id, kind, seq)
);
CREATE UNIQUE INDEX estimate_applied_successor ON ctr.estimate_revisions(previous_id)
    WHERE applied_at IS NOT NULL AND previous_id IS NOT NULL;
"""


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0084_clobe_sync")]
    operations = [migrations.RunSQL(SQL)]
