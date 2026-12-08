"""Finance defaults. The fallback is the stored contract kind code from migration 0029."""
BILLING_PARTNER_SQL = """CASE WHEN c.kind=COALESCE(
    (SELECT code FROM ops.settings_nodes WHERE system_key='contract.kind.subcontract' LIMIT 1),
    '하도급') THEN c.sub_client_id ELSE c.client_id END"""
