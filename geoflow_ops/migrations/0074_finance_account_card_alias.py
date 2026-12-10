from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0072_invoice_source_fields")]
    operations = [
        migrations.RunSQL("ALTER TABLE fin.accounts ADD COLUMN display_alias text"),
        migrations.RunSQL("ALTER TABLE fin.cards ADD COLUMN display_alias text"),
    ]
