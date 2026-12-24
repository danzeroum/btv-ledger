-- BTV-LEDGER-STD-001 L5: roles for the PostgreSQL 16 store.
-- Apply as a role that can CREATE ROLE (for example the host migration role).
-- Idempotent: safe to re-run.
--
-- Hardening notes for the host:
--   * The schema owner (for example `btv_ledger_owner`, or the host migration role)
--     MUST be a non-superuser role without BYPASSRLS, so FORCE ROW LEVEL SECURITY
--     applies to it as well.
--   * `pg_hba.conf` MUST require `scram-sha-256` for host connections
--     (`password_encryption = scram-sha-256` in postgresql.conf).
--   * `btv_ledger_app` is NOLOGIN; the host grants it to a login role that never has
--     BYPASSRLS (`GRANT btv_ledger_app TO btv_ledger_svc;`).

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'btv_ledger_app') THEN
        CREATE ROLE btv_ledger_app
            NOLOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOINHERIT
            NOBYPASSRLS;
    ELSE
        ALTER ROLE btv_ledger_app
            NOLOGIN
            NOSUPERUSER
            NOCREATEDB
            NOCREATEROLE
            NOINHERIT
            NOBYPASSRLS;
    END IF;
END
$$;
