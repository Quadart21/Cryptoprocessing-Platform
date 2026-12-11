-- Safe cleanup for the Dec 2026 signup floods.
-- Run on production Postgres only after review.
-- Deletes pending_review tenants whose owner email matches probe patterns
-- (euploading.com, mail2me.co, oast/interactsh hosts, SSTI/shell markers)
-- or cycling fake brand names, and that have no invoices / balances / ledger /
-- payouts / active projects.
--
-- Usage (API host or DB host with psql):
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f ops/scripts/cleanup_signup_spam.sql
--
-- Preview first:
--   see SELECT at top; DELETE runs only for matching pending tenants without history.

BEGIN;

CREATE TEMP TABLE spam_tenants ON COMMIT DROP AS
SELECT t.id AS tenant_id, t.name, u.email, t.created_at
FROM tenants t
JOIN users u ON u.tenant_id = t.id AND u.role = 'tenant_owner'
WHERE t.status = 'pending_review'
  AND (
    lower(u.email) LIKE '%@euploading.com'
    OR lower(u.email) LIKE '%@mail2me.co'
    OR lower(u.email) LIKE '%@%@%'
    OR lower(u.email) LIKE '%{{%'
    OR lower(u.email) LIKE '%}}%'
    OR lower(u.email) LIKE '%$(%'
    OR lower(u.email) LIKE '%${%'
    OR lower(u.email) LIKE '%oast.%'
    OR lower(u.email) LIKE '%interact.sh%'
    OR lower(u.email) LIKE '%burpcollaborator%'
    OR lower(t.name) ~* '^burstco([-_].*)?$'
    OR lower(t.name) ~* '^[di]?[0-9]{4,6}[[:space:]]*co$'
    OR lower(trim(t.name)) IN (
      'beacon hill bakery',
      'harborline freight',
      'cedar stone landscaping',
      'lakeshore dental group',
      'ironwood coffee roasters',
      'fairview auto works'
    )
  );

-- Preview
SELECT * FROM spam_tenants ORDER BY created_at;

-- Skip anyone with financial / active history
DELETE FROM spam_tenants st
WHERE EXISTS (SELECT 1 FROM invoices i WHERE i.tenant_id = st.tenant_id)
   OR EXISTS (SELECT 1 FROM payout_requests p WHERE p.tenant_id = st.tenant_id)
   OR EXISTS (SELECT 1 FROM tenant_balances b WHERE b.tenant_id = st.tenant_id)
   OR EXISTS (SELECT 1 FROM ledger_entries l WHERE l.tenant_id = st.tenant_id)
   OR EXISTS (
        SELECT 1 FROM projects p
        WHERE p.tenant_id = st.tenant_id AND p.status = 'active'
      );

SELECT count(*) AS will_delete FROM spam_tenants;

-- Child rows (mirror admin delete_tenant order, scoped to spam set)
DELETE FROM provider_events pe
USING invoices i
WHERE pe.invoice_id = i.id
  AND i.tenant_id IN (SELECT tenant_id FROM spam_tenants);

DELETE FROM user_sessions us
USING users u
WHERE us.user_id = u.id
  AND u.tenant_id IN (SELECT tenant_id FROM spam_tenants);

DELETE FROM invite_tokens it
USING users u
WHERE it.user_id = u.id
  AND u.tenant_id IN (SELECT tenant_id FROM spam_tenants);

DELETE FROM api_keys ak
USING projects p
WHERE ak.project_id = p.id
  AND p.tenant_id IN (SELECT tenant_id FROM spam_tenants);

DELETE FROM projects WHERE tenant_id IN (SELECT tenant_id FROM spam_tenants);
DELETE FROM users WHERE tenant_id IN (SELECT tenant_id FROM spam_tenants);
DELETE FROM tenant_fee_policies WHERE tenant_id IN (SELECT tenant_id FROM spam_tenants);
DELETE FROM tenants WHERE id IN (SELECT tenant_id FROM spam_tenants);

COMMIT;
