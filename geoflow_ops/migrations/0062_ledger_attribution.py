from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("webgisapp", "0059_finance_settlement")]
    operations = [migrations.RunSQL("""
        ALTER TABLE fin.transactions ADD COLUMN office_common boolean NOT NULL DEFAULT false,
            ADD CONSTRAINT transaction_office_without_contract CHECK (NOT office_common OR contract_id IS NULL);
        CREATE TABLE fin.category_reporting (
            category_id uuid PRIMARY KEY REFERENCES ops.settings_nodes(id) ON DELETE CASCADE,
            treatment text NOT NULL CHECK (treatment IN ('income','expense','exclude'))
        );
        INSERT INTO ops.settings_nodes(parent_id,code,name,node_type,ord)
        SELECT c.id,t.code,t.name,'value',t.ord FROM ops.settings_nodes c CROSS JOIN (VALUES
            ('rent','임차료',91),('telecom','통신비',92),('bank_fee','금융수수료',93),
            ('interest_income','예금이자',94),('internal_transfer','내부이체',95),
            ('deposit_return','보증금 회수',96)
        ) t(code,name,ord) WHERE c.field_ref='finance.transaction_category'
        ON CONFLICT DO NOTHING;
        INSERT INTO fin.category_reporting(category_id, treatment)
        SELECT v.id, CASE WHEN v.code IN ('contract_payment','interest_income') THEN 'income'
            WHEN v.code IN ('internal_transfer','deposit_return') THEN 'exclude' ELSE 'expense' END
        FROM ops.settings_nodes c JOIN ops.settings_nodes v ON v.parent_id=c.id
        WHERE c.field_ref='finance.transaction_category' AND v.node_type='value'
          AND v.code IN ('contract_payment','outsourcing','labor','equipment','vehicle','travel','supplies','tax','rent','telecom','bank_fee','interest_income','internal_transfer','deposit_return');
    """, """
        DROP TABLE fin.category_reporting;
        ALTER TABLE fin.transactions DROP COLUMN office_common;
    """)]
