from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0070_finance_direct_links")]
    operations = [
        migrations.RunSQL(
            "ALTER TABLE fin.tax_invoices ADD COLUMN source_item_name text, ADD COLUMN source_note text"
        ),
    ]
