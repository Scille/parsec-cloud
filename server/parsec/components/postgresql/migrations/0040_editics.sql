-- Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

-------------------------------------------------------
--  Migration
--
-- Durable storage for Editics collaborative editing sessions,
-- replacing the deprecated Cryptpad sessions storage.
-------------------------------------------------------

CREATE TABLE editics_session (
    _id SERIAL PRIMARY KEY,
    realm INTEGER
    CONSTRAINT editics_session_realm_fkey REFERENCES realm (_id) ON DELETE CASCADE
    NOT NULL,
    document_id UUID NOT NULL,
    created_at BIGINT NOT NULL,
    initial_content_key_index INTEGER NOT NULL,
    last_change_or_truncate_timestamp BIGINT NOT NULL,
    -- NULL if all changes have been persisted into the workspace file
    first_change_or_truncate_since_persist_timestamp BIGINT,
    last_persisted_timestamp BIGINT NOT NULL,
    -- Timestamp of the last content activity (upload, change, truncation, persist),
    -- used to purge stalled sessions whose unpersisted changes are too old.
    last_activity_at BIGINT NOT NULL,
    -- NULL when the server knows there are no participants in the session,
    -- otherwise periodically refreshed while participants are connected.
    participants_heartbeat BIGINT,

    UNIQUE (realm, document_id)
);

CREATE TABLE editics_initial_content_part (
    _id SERIAL PRIMARY KEY,
    editics_session INTEGER
    CONSTRAINT editics_initial_content_part_editics_session_fkey REFERENCES editics_session (
        _id
    ) ON DELETE CASCADE
    NOT NULL,
    part_index INTEGER NOT NULL,
    content BYTEA NOT NULL,

    UNIQUE (editics_session, part_index)
);

CREATE TABLE editics_change (
    _id SERIAL PRIMARY KEY,
    editics_session INTEGER
    CONSTRAINT editics_change_editics_session_fkey REFERENCES editics_session (
        _id
    ) ON DELETE CASCADE
    NOT NULL,
    change_index INTEGER NOT NULL,
    timestamp BIGINT NOT NULL,
    author_device_id UUID NOT NULL,
    author_index INTEGER NOT NULL,
    key_index INTEGER NOT NULL,
    ciphertext BYTEA NOT NULL,

    UNIQUE (editics_session, change_index)
);


-------------------------------------------------------
--  Migration
--
-- Remove the deprecated Cryptpad session storage
-------------------------------------------------------

DROP TABLE cryptpad_session;
