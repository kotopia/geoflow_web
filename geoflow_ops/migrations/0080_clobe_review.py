from django.db import migrations

SQL = """
CREATE TABLE fin.clobe_labels (
    org_id uuid REFERENCES ops.my_org_units(id),
    category_id uuid REFERENCES ops.settings_nodes(id),
    label text NOT NULL CHECK(length(label) BETWEEN 1 AND 150),
    PRIMARY KEY(org_id,category_id)
);
CREATE TABLE fin.clobe_observations (
    org_id uuid NOT NULL REFERENCES ops.my_org_units(id),
    transaction_id uuid NOT NULL REFERENCES fin.transactions(id) ON DELETE CASCADE,
    observed_at timestamptz NOT NULL DEFAULT now(),
    source_at timestamp NOT NULL, traded_at timestamp NOT NULL,
    actor text NOT NULL,
    bank_label text NOT NULL, group_label text NOT NULL,
    party_label text NOT NULL, evidence text NOT NULL,
    PRIMARY KEY(org_id,transaction_id,source_at)
);
"""


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0078_contract_settlement")]
    operations = [migrations.RunSQL(SQL)]
