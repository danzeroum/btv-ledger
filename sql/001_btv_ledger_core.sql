-- BTV-LEDGER-STD-001 L1, L2, L3 and L5: schema, tables, invariants and triggers.
-- Linear migration: apply after `000_roles_template.sql`.
-- Idempotent: safe to re-run.

CREATE SCHEMA IF NOT EXISTS btv_ledger;

-- L3: one row per (tenant_id, stream_id) holds the head. Writers lock this row with
-- SELECT ... FOR UPDATE inside the append transaction, so two writers cannot fork.
CREATE TABLE IF NOT EXISTS btv_ledger.ledger_streams (
    tenant_id      TEXT        NOT NULL CHECK (tenant_id ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'),
    stream_id      TEXT        NOT NULL CHECK (stream_id ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'),
    last_seq       BIGINT      NOT NULL DEFAULT 0 CHECK (last_seq >= 0),
    head_hash      CHAR(64)    NOT NULL DEFAULT repeat('0', 64)
                               CHECK (head_hash ~ '^[0-9a-f]{64}$'),
    failure_mode   TEXT        NOT NULL DEFAULT 'fail_closed'
                               CHECK (failure_mode IN ('fail_closed', 'degraded_alert')),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, stream_id)
);

-- L2: the append-only hash chain. Every column mirrors btv.ledger.entry.v1.
CREATE TABLE IF NOT EXISTS btv_ledger.ledger_entries (
    tenant_id             TEXT        NOT NULL CHECK (tenant_id ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'),
    stream_id             TEXT        NOT NULL CHECK (stream_id ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'),
    seq                   BIGINT      NOT NULL CHECK (seq >= 1),
    schema_version        INTEGER     NOT NULL DEFAULT 1 CHECK (schema_version = 1),
    prev_hash             CHAR(64)    NOT NULL CHECK (prev_hash ~ '^[0-9a-f]{64}$'),
    entry_hash            CHAR(64)    NOT NULL CHECK (entry_hash ~ '^[0-9a-f]{64}$'),
    hash_algorithm        TEXT        NOT NULL DEFAULT 'sha256' CHECK (hash_algorithm = 'sha256'),
    occurred_at           TEXT        NOT NULL
                                      CHECK (occurred_at ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z$'),
    source_pillar         TEXT        NOT NULL
                                      CHECK (source_pillar IN ('btv-qr', 'btv-sync', 'btv-guard', 'btv-ledger', 'host')),
    event_type            TEXT        NOT NULL CHECK (event_type ~ '^[a-z][a-z0-9_]{0,63}$'),
    actor_kind            TEXT        NOT NULL
                                      CHECK (actor_kind IN ('system', 'human', 'external', 'unknown')),
    actor_ref             TEXT        NOT NULL CHECK (actor_ref ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'),
    outcome               TEXT        NOT NULL CHECK (outcome ~ '^[a-z][a-z0-9_]{0,63}$'),
    policy_ref            TEXT        NOT NULL CHECK (policy_ref ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'),
    metadata              JSONB       NOT NULL
                                      CHECK (jsonb_typeof(metadata) = 'object')
                                      CHECK (octet_length(metadata::text) <= 4096),
    idempotency_key       TEXT        NULL CHECK (idempotency_key ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'),
    payload_hash          CHAR(64)    NULL CHECK (payload_hash ~ '^[0-9a-f]{64}$'),
    payload_hash_algorithm TEXT       NULL
                                      CHECK (payload_hash_algorithm IN ('sha256', 'hmac-sha256')),
    PRIMARY KEY (tenant_id, stream_id, seq),
    FOREIGN KEY (tenant_id, stream_id)
        REFERENCES btv_ledger.ledger_streams (tenant_id, stream_id)
        ON DELETE RESTRICT,
    -- L1.3: payload_hash and payload_hash_algorithm appear together or not at all.
    CONSTRAINT ck_ledger_entries_payload_pair
        CHECK ((payload_hash IS NULL) = (payload_hash_algorithm IS NULL)),
    -- L2.2: only seq 1 may carry the all-zero prev_hash, and seq 1 must carry it.
    CONSTRAINT ck_ledger_entries_genesis
        CHECK ((seq = 1 AND prev_hash = repeat('0', 64))
            OR (seq > 1 AND prev_hash <> repeat('0', 64)))
);

-- L1.4: one entry per (tenant_id, stream_id, idempotency_key).
CREATE UNIQUE INDEX IF NOT EXISTS uq_ledger_entries_idempotency
    ON btv_ledger.ledger_entries (tenant_id, stream_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

-- L6: append-only checkpoints. Every column mirrors btv.ledger.checkpoint.v1.
CREATE TABLE IF NOT EXISTS btv_ledger.ledger_checkpoints (
    tenant_id           TEXT        NOT NULL CHECK (tenant_id ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'),
    stream_id           TEXT        NOT NULL CHECK (stream_id ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'),
    last_seq            BIGINT      NOT NULL CHECK (last_seq >= 1),
    schema_version      INTEGER     NOT NULL DEFAULT 1 CHECK (schema_version = 1),
    head_hash           CHAR(64)    NOT NULL CHECK (head_hash ~ '^[0-9a-f]{64}$'),
    entry_count         BIGINT      NOT NULL CHECK (entry_count >= 1),
    anchored_at         TEXT        NOT NULL
                                    CHECK (anchored_at ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z$'),
    hash_algorithm      TEXT        NOT NULL DEFAULT 'sha256' CHECK (hash_algorithm = 'sha256'),
    signature           TEXT        NULL CHECK (signature ~ '^[0-9a-f]{64,128}$'),
    signature_algorithm TEXT        NULL CHECK (signature_algorithm IN ('hmac-sha256', 'ed25519')),
    key_id              TEXT        NULL CHECK (key_id ~ '^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$'),
    PRIMARY KEY (tenant_id, stream_id, last_seq),
    FOREIGN KEY (tenant_id, stream_id)
        REFERENCES btv_ledger.ledger_streams (tenant_id, stream_id)
        ON DELETE RESTRICT,
    -- L6.4: the signature trio appears all together or not at all.
    CONSTRAINT ck_ledger_checkpoints_signature_trio
        CHECK ((signature IS NULL AND signature_algorithm IS NULL AND key_id IS NULL)
            OR (signature IS NOT NULL AND signature_algorithm IS NOT NULL AND key_id IS NOT NULL))
);

-- L5.4: defense in depth. No role, privileged or not, may update or delete chain rows.
CREATE OR REPLACE FUNCTION btv_ledger.prevent_ledger_mutation()
    RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog, btv_ledger
AS $$
BEGIN
    RAISE EXCEPTION 'btv_ledger tables are append-only'
        USING ERRCODE = '42501';
END
$$;

DROP TRIGGER IF EXISTS trg_ledger_entries_append_only ON btv_ledger.ledger_entries;
CREATE TRIGGER trg_ledger_entries_append_only
    BEFORE UPDATE OR DELETE ON btv_ledger.ledger_entries
    FOR EACH ROW EXECUTE FUNCTION btv_ledger.prevent_ledger_mutation();

DROP TRIGGER IF EXISTS trg_ledger_checkpoints_append_only ON btv_ledger.ledger_checkpoints;
CREATE TRIGGER trg_ledger_checkpoints_append_only
    BEFORE UPDATE OR DELETE ON btv_ledger.ledger_checkpoints
    FOR EACH ROW EXECUTE FUNCTION btv_ledger.prevent_ledger_mutation();

-- L5.3: ledger_streams rows may move the head forward but never regress or be deleted.
CREATE OR REPLACE FUNCTION btv_ledger.guard_stream_update()
    RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog, btv_ledger
AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'btv_ledger.ledger_streams is append-only'
            USING ERRCODE = '42501';
    END IF;
    IF NEW.last_seq < OLD.last_seq THEN
        RAISE EXCEPTION 'btv_ledger.ledger_streams.last_seq cannot regress'
            USING ERRCODE = '42501';
    END IF;
    IF NEW.last_seq = OLD.last_seq AND NEW.head_hash <> OLD.head_hash THEN
        RAISE EXCEPTION 'btv_ledger.ledger_streams.head_hash cannot change without a new seq'
            USING ERRCODE = '42501';
    END IF;
    IF NEW.tenant_id <> OLD.tenant_id OR NEW.stream_id <> OLD.stream_id THEN
        RAISE EXCEPTION 'btv_ledger.ledger_streams keys are immutable'
            USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS trg_ledger_streams_guard ON btv_ledger.ledger_streams;
CREATE TRIGGER trg_ledger_streams_guard
    BEFORE UPDATE OR DELETE ON btv_ledger.ledger_streams
    FOR EACH ROW EXECUTE FUNCTION btv_ledger.guard_stream_update();

-- L1.5: metadata parity with the JSON Schema and the Python model. A trigger is used
-- because CHECK constraints cannot contain subqueries. Raises check_violation (23514).
CREATE OR REPLACE FUNCTION btv_ledger.validate_entry_metadata()
    RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog, btv_ledger
AS $$
DECLARE
    item record;
BEGIN
    IF jsonb_typeof(NEW.metadata) IS DISTINCT FROM 'object' THEN
        RAISE EXCEPTION 'metadata must be a JSON object' USING ERRCODE = '23514';
    END IF;
    IF (SELECT count(*) FROM jsonb_object_keys(NEW.metadata)) > 32 THEN
        RAISE EXCEPTION 'metadata has more than 32 keys' USING ERRCODE = '23514';
    END IF;
    FOR item IN SELECT key, value FROM jsonb_each(NEW.metadata) LOOP
        IF item.key !~ '^[a-z][a-z0-9_]{0,63}$' THEN
            RAISE EXCEPTION 'metadata keys must be snake_case codes' USING ERRCODE = '23514';
        END IF;
        IF jsonb_typeof(item.value) NOT IN ('string', 'number', 'boolean', 'null') THEN
            RAISE EXCEPTION 'metadata values must be scalar' USING ERRCODE = '23514';
        END IF;
        IF jsonb_typeof(item.value) = 'number' AND item.value::text !~ '^-?[0-9]+$' THEN
            RAISE EXCEPTION 'metadata numbers must be integers' USING ERRCODE = '23514';
        END IF;
        IF jsonb_typeof(item.value) = 'string' AND length(item.value #>> '{}') > 256 THEN
            RAISE EXCEPTION 'metadata string value is too long' USING ERRCODE = '23514';
        END IF;
    END LOOP;
    RETURN NEW;
END
$$;

DROP TRIGGER IF EXISTS trg_ledger_entries_metadata ON btv_ledger.ledger_entries;
CREATE TRIGGER trg_ledger_entries_metadata
    BEFORE INSERT ON btv_ledger.ledger_entries
    FOR EACH ROW EXECUTE FUNCTION btv_ledger.validate_entry_metadata();
