from django.db import migrations

SQL = """
ALTER TABLE fin.clobe_observations ADD COLUMN source_memo text;
CREATE TABLE fin.clobe_bank_snapshot (
    org_id uuid NOT NULL REFERENCES ops.my_org_units(id),
    transaction_id uuid NOT NULL REFERENCES fin.transactions(id) ON DELETE CASCADE,
    company_id text NOT NULL,
    account_id bigint NOT NULL,
    bank_id bigint NOT NULL,
    label_id bigint,
    category_id bigint,
    is_unclassified boolean,
    source_memo text,
    read_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY(org_id, transaction_id),
    UNIQUE(org_id,company_id,account_id,bank_id)
);
"""


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0080_clobe_review")]
    operations = [migrations.RunSQL(SQL)]
