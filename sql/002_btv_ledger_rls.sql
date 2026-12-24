-- BTV-LEDGER-STD-001 L5: fail-closed row-level security and least privilege.
-- Linear migration: apply after `001_btv_ledger_core.sql`.
-- Idempotent: safe to re-run.

-- Fail-closed tenant context. Absent, empty or whitespace-only returns NULL, so no row
-- is visible or writable. search_path is pinned.
CREATE OR REPLACE FUNCTION btv_ledger.current_tenant_id()
    RETURNS text
    LANGUAGE sql
    STABLE
    SET search_path = pg_catalog, btv_ledger
AS $$
    SELECT NULLIF(btrim(current_setting('app.current_tenant_id', true)), '')
$$;

ALTER TABLE btv_ledger.ledger_streams ENABLE ROW LEVEL SECURITY;
ALTER TABLE btv_ledger.ledger_streams FORCE ROW LEVEL SECURITY;
ALTER TABLE btv_ledger.ledger_entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE btv_ledger.ledger_entries FORCE ROW LEVEL SECURITY;
ALTER TABLE btv_ledger.ledger_checkpoints ENABLE ROW LEVEL SECURITY;
ALTER TABLE btv_ledger.ledger_checkpoints FORCE ROW LEVEL SECURITY;

-- One policy per table, keyed by tenant_id. USING filters reads; WITH CHECK guards writes.
DROP POLICY IF EXISTS ledger_streams_tenant_isolation ON btv_ledger.ledger_streams;
CREATE POLICY ledger_streams_tenant_isolation ON btv_ledger.ledger_streams
    FOR ALL
    USING (tenant_id = btv_ledger.current_tenant_id())
    WITH CHECK (tenant_id = btv_ledger.current_tenant_id());

DROP POLICY IF EXISTS ledger_entries_tenant_isolation ON btv_ledger.ledger_entries;
CREATE POLICY ledger_entries_tenant_isolation ON btv_ledger.ledger_entries
    FOR ALL
    USING (tenant_id = btv_ledger.current_tenant_id())
    WITH CHECK (tenant_id = btv_ledger.current_tenant_id());

DROP POLICY IF EXISTS ledger_checkpoints_tenant_isolation ON btv_ledger.ledger_checkpoints;
CREATE POLICY ledger_checkpoints_tenant_isolation ON btv_ledger.ledger_checkpoints
    FOR ALL
    USING (tenant_id = btv_ledger.current_tenant_id())
    WITH CHECK (tenant_id = btv_ledger.current_tenant_id());

-- L5.3: least privilege for the application role.
REVOKE ALL ON SCHEMA btv_ledger FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA btv_ledger FROM PUBLIC, btv_ledger_app;

GRANT USAGE ON SCHEMA btv_ledger TO btv_ledger_app;
GRANT SELECT, INSERT, UPDATE ON btv_ledger.ledger_streams TO btv_ledger_app;
GRANT SELECT, INSERT ON btv_ledger.ledger_entries TO btv_ledger_app;
GRANT SELECT, INSERT ON btv_ledger.ledger_checkpoints TO btv_ledger_app;
GRANT EXECUTE ON FUNCTION btv_ledger.current_tenant_id() TO btv_ledger_app;
