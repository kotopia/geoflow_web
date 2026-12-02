from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0060_merge_finance_settlement")]
    operations = [migrations.RunSQL("""
        CREATE TABLE fin.ibk_collection (
            singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
            account_id uuid NOT NULL REFERENCES fin.accounts,
            org_id uuid NOT NULL,
            credentials text NOT NULL,
            start_date date NOT NULL,
            daily boolean NOT NULL DEFAULT false,
            status text NOT NULL DEFAULT '준비',
            run_id uuid, attempted_at timestamptz, success_at timestamptz,
            inserted integer, duplicates integer
        )
    """)]
