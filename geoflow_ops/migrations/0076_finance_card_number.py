from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0074_finance_account_card_alias")]
    operations = [
        migrations.RunSQL("ALTER TABLE fin.cards ADD COLUMN number_ciphertext bytea"),
    ]
