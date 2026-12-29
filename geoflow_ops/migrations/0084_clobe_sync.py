from django.db import migrations

SQL = """
CREATE TABLE fin.clobe_sync (
    org_id uuid PRIMARY KEY REFERENCES ops.my_org_units(id),
    company_id text NOT NULL,
    checked_at timestamptz NOT NULL DEFAULT now(),
    report jsonb NOT NULL
);
CREATE TABLE fin.clobe_sources (
    org_id uuid NOT NULL REFERENCES fin.clobe_sync(org_id),
    kind text NOT NULL CHECK(kind IN ('bank','SALES','PURCHASE','link')),
    remote_key text NOT NULL,
    local_id uuid NOT NULL,
    fingerprint text NOT NULL,
    PRIMARY KEY(org_id,kind,remote_key)
);
CREATE UNIQUE INDEX clobe_local_source ON fin.clobe_sources(org_id,kind,local_id)
WHERE kind <> 'link';
"""


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0082_clobe_memos")]
    operations = [migrations.RunSQL(SQL)]
