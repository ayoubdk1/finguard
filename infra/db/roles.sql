-- Least-privilege PostgreSQL roles for FinGuard (Section 3.2)
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finguard_migrator') THEN
        CREATE ROLE finguard_migrator NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finguard_app') THEN
        CREATE ROLE finguard_app NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finguard_readonly') THEN
        CREATE ROLE finguard_readonly NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finguard_worker') THEN
        CREATE ROLE finguard_worker NOLOGIN;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO finguard_migrator, finguard_app, finguard_readonly, finguard_worker;

-- Migrator: DDL & full schema ownership capability
GRANT CREATE ON SCHEMA public TO finguard_migrator;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO finguard_migrator;
GRANT ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public TO finguard_migrator;

-- App: DML only; strictly append-only on ledger_entries and audit_log (no UPDATE/DELETE)
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO finguard_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO finguard_app;
REVOKE UPDATE, DELETE, TRUNCATE ON ledger_entries FROM finguard_app;
REVOKE UPDATE, DELETE, TRUNCATE ON audit_log FROM finguard_app;

-- Read-only: SELECT only
GRANT SELECT ON ALL TABLES IN SCHEMA public TO finguard_readonly;

-- Worker: outbox & fraud processing
GRANT SELECT, INSERT, UPDATE ON outbox_events, processed_events, fraud_alerts TO finguard_worker;
