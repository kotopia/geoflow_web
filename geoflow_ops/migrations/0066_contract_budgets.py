from django.db import migrations


class Migration(migrations.Migration):
    # Keep the finance-only rollout independent of the retired IBK branch.
    dependencies = [("webgisapp", "0064_ledger_tools")]
    operations = [
        migrations.RunSQL(
            """
        CREATE TABLE fin.contract_budgets (
            contract_id uuid PRIMARY KEY REFERENCES ctr.contracts(id) ON DELETE CASCADE,
            supply numeric(18,0) NOT NULL CHECK (supply > 0),
            amounts jsonb NOT NULL CHECK (jsonb_typeof(amounts)='object'),
            revision integer NOT NULL DEFAULT 1
        )
    """,
            "DROP TABLE fin.contract_budgets",
        )
    ]
