"""Explicit invoice/bank matching does not create a claim or post cash twice."""
from django.db import migrations

SQL = """
CREATE TABLE fin.invoice_bank_links (
    invoice_id uuid NOT NULL REFERENCES fin.tax_invoices(id) ON DELETE RESTRICT,
    transaction_id uuid NOT NULL REFERENCES fin.transactions(id) ON DELETE RESTRICT,
    amount numeric(18,0) NOT NULL CHECK (amount > 0),
    PRIMARY KEY (invoice_id, transaction_id)
);
CREATE INDEX invoice_bank_transaction_idx ON fin.invoice_bank_links(transaction_id);
"""


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0068_finance_categories")]
    operations = [migrations.RunSQL(SQL)]
