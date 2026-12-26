from django.db import migrations

SQL = """
CREATE TABLE fin.settlement_groups (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    contract_id uuid NOT NULL REFERENCES ctr.contracts(id),
    kind text NOT NULL CHECK(kind IN ('annual','outsource')),
    name text NOT NULL CHECK(length(name) BETWEEN 1 AND 150),
    period integer NOT NULL CHECK(period BETWEEN 1900 AND 9999),
    amount numeric(18,0) NOT NULL CHECK(amount>0),
    partner_id uuid REFERENCES ctr.partners(id),
    revision integer NOT NULL DEFAULT 1,
    CHECK((kind='outsource') = (partner_id IS NOT NULL)),
    UNIQUE(contract_id,kind,period,name)
);
CREATE TABLE fin.settlement_members (
    group_id uuid NOT NULL REFERENCES fin.settlement_groups(id) ON DELETE CASCADE,
    claim_id uuid UNIQUE REFERENCES fin.claims(id) ON DELETE CASCADE,
    payment_request_id uuid UNIQUE REFERENCES fin.payment_requests(id) ON DELETE CASCADE,
    invoice_id uuid UNIQUE REFERENCES fin.tax_invoices(id) ON DELETE CASCADE,
    transaction_id uuid UNIQUE REFERENCES fin.transactions(id) ON DELETE CASCADE,
    CHECK(num_nonnulls(claim_id,payment_request_id,invoice_id,transaction_id)=1)
);
CREATE INDEX ON fin.settlement_members(group_id);
"""


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0076_finance_card_number")]
    operations = [migrations.RunSQL(SQL)]
