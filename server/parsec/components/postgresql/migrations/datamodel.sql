-- Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

-- This SQL script is not actually used to initialize the database: we rely
-- on all the migrations scripts for that (even if the database is brand new !).
-- The true role of this script is to provide a unified and up to date view
-- of the current datamodel.
-- On top of that we test the migrations and this script against each other to
-- ensure consistency.

-------------------------------------------------------
--  Account
-------------------------------------------------------


CREATE TABLE account (
    _id SERIAL PRIMARY KEY,
    email VARCHAR(254) UNIQUE NOT NULL,
    -- Not used by Parsec Account but works as a quality-of-life feature
    -- to allow pre-filling human handle during enrollment.
    human_handle_label VARCHAR(254) NOT NULL,
    -- Account marked as deleted is a special case:
    -- - By definition, a deleted account shouldn't be present in the database...
    -- - ...however it is convenient to leave the actual deletion to a dedicated script run
    --   periodically (this typically simplifies the recovery of an account deleted by mistake).
    -- In a nutshell: an account marked as deleted is always ignored, except when creating
    -- a new account in which case the deleted account is not overwritten but instead restored
    -- (i.e. `deleted_on` is set to NULL, and a new vault & authentication method is inserted).
    --
    -- NULL if not deleted
    deleted_on TIMESTAMPTZ
);


CREATE TABLE vault (
    _id SERIAL PRIMARY KEY,
    account INTEGER
    CONSTRAINT vault_account_fkey REFERENCES account (_id) ON DELETE CASCADE
    NOT NULL
);


CREATE TABLE vault_item (
    _id SERIAL PRIMARY KEY,
    vault INTEGER
    CONSTRAINT vault_item_vault_fkey REFERENCES vault (_id) ON DELETE CASCADE
    NOT NULL,
    fingerprint BYTEA NOT NULL,
    data BYTEA NOT NULL,
    UNIQUE (vault, fingerprint)
);


CREATE TYPE PASSWORD_ALGORITHM AS ENUM ('ARGON2ID');


CREATE TABLE vault_authentication_method (
    _id SERIAL PRIMARY KEY,
    auth_method_id UUID UNIQUE NOT NULL,
    vault INTEGER
    CONSTRAINT vault_authentication_method_vault_fkey REFERENCES vault (_id) ON DELETE CASCADE
    NOT NULL,
    created_on TIMESTAMPTZ NOT NULL,
    -- IP address of the HTTP request that created the authentication method
    -- (either by account creation, vault key rotation or account recovery)
    -- Can be unknown (i.e. empty string) since this information is optional in
    -- ASGI (see
    -- https://asgi.readthedocs.io/en/latest/specs/www.html#http-connection-scope).
    created_by_ip TEXT NOT NULL,
    -- User agent header of the HTTP request that created the vault.
    created_by_user_agent TEXT NOT NULL,
    -- Secret key used for HMAC based authentication with the server
    mac_key BYTEA NOT NULL,
    -- Vault key encrypted with the `auth_method_secret_key` see rfc 1014
    vault_key_access BYTEA NOT NULL,
    -- Auth method can be of two types:
    -- - ClientProvided, for which the client is able to store
    --   `auth_method_master_secret` all by itself.
    -- - Password, for which the client must obtain some configuration
    --   (i.e. this field !) from the server in order to know how
    --   to turn the password into `auth_method_master_secret`.
    -- NULL in case of `ClientProvided`.
    password_algorithm PASSWORD_ALGORITHM,
    -- `password_algorithm_argon2id_*` fields are expected to be:
    -- - NOT NULL if `password_algorithm` == 'ARGON2ID'
    -- - NULL if `password_algorithm` != 'ARGON2ID'
    password_algorithm_argon2id_opslimit INTEGER,
    password_algorithm_argon2id_memlimit_kb INTEGER,
    password_algorithm_argon2id_parallelism INTEGER,
    -- Note that only the current vault contains auth methods that are not disabled
    -- NULL if not disabled
    disabled_on TIMESTAMPTZ
);


CREATE TABLE account_create_validation_code (
    email VARCHAR(256) PRIMARY KEY NOT NULL,
    validation_code VARCHAR(6) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    failed_attempts INTEGER DEFAULT 0
);


CREATE TABLE account_delete_validation_code (
    account INTEGER
    CONSTRAINT account_delete_validation_code_pkey PRIMARY KEY
    CONSTRAINT account_delete_validation_code_account_fkey REFERENCES account (_id) ON DELETE CASCADE
    NOT NULL,
    validation_code VARCHAR(6) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    failed_attempts INTEGER DEFAULT 0
);


CREATE TABLE account_recover_validation_code (
    account INTEGER
    CONSTRAINT account_recover_validation_code_pkey PRIMARY KEY
    CONSTRAINT account_recover_validation_code_account_fkey REFERENCES account (_id) ON DELETE CASCADE
    NOT NULL,
    validation_code VARCHAR(6) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    failed_attempts INTEGER DEFAULT 0
);

-------------------------------------------------------
--  Organization
-------------------------------------------------------


CREATE TABLE organization (
    _id SERIAL PRIMARY KEY,
    organization_id VARCHAR(32) UNIQUE NOT NULL,
    -- NULL if the organization was spontaneously created (i.e. as part
    -- of organization bootstrap)
    bootstrap_token VARCHAR(32),
    -- NULL if not bootstrapped
    root_verify_key BYTEA,
    -- NULL if not expired
    _expired_on TIMESTAMPTZ,
    user_profile_outsider_allowed BOOLEAN NOT NULL,
    -- NULL if no limit
    active_users_limit INTEGER,
    is_expired BOOLEAN NOT NULL,
    -- NULL if not bootstrapped
    _bootstrapped_on TIMESTAMPTZ,
    _created_on TIMESTAMPTZ NOT NULL,
    -- NULL for non-sequestered organization
    sequester_authority_certificate BYTEA,
    -- NULL for non-sequestered organization
    sequester_authority_verify_key_der BYTEA,
    realm_minimum_archiving_period_before_deletion INTEGER NOT NULL,
    -- NULL if no Term Of Service (TOS) is set
    tos_updated_on TIMESTAMPTZ,
    -- NULL if no Term Of Service (TOS) is set
    -- Stores as JSON a mapping of locale as key and URL as value
    -- e.g. {"en_US": "https://example.com/tos_en.html", "fr_FR": "https://example.com/tos_fr.html"}
    tos_per_locale_urls JSON
);

-------------------------------------------------------
-- Sequester
-------------------------------------------------------
CREATE TYPE SEQUESTER_SERVICE_TYPE AS ENUM ('STORAGE', 'WEBHOOK');

CREATE TABLE sequester_service (
    _id SERIAL PRIMARY KEY,
    service_id UUID NOT NULL,
    organization INTEGER
    CONSTRAINT sequester_service_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    service_certificate BYTEA NOT NULL,
    service_label VARCHAR(254) NOT NULL,
    created_on TIMESTAMPTZ NOT NULL,
    disabled_on TIMESTAMPTZ, -- NULL if currently enabled
    webhook_url TEXT, -- NULL if service_type != WEBHOOK;
    service_type SEQUESTER_SERVICE_TYPE NOT NULL,

    revoked_on TIMESTAMPTZ, -- NULL if not yet revoked
    sequester_revoked_service_certificate BYTEA, -- NULL if not yet revoked

    UNIQUE (organization, service_id)
);

-------------------------------------------------------
--  User
-------------------------------------------------------


CREATE TABLE human (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT human_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    email VARCHAR(254) NOT NULL,
    label VARCHAR(254) NOT NULL,

    UNIQUE (organization, email)
);


CREATE TYPE USER_PROFILE AS ENUM ('ADMIN', 'STANDARD', 'OUTSIDER');


CREATE TABLE user_ (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT user_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    user_id UUID NOT NULL,
    user_certificate BYTEA NOT NULL,
    -- NULL if certifier is the Root Verify Key
    user_certifier INTEGER,
    created_on TIMESTAMPTZ NOT NULL,
    -- NULL if not yet revoked
    revoked_on TIMESTAMPTZ,
    -- NULL if not yet revoked
    revoked_user_certificate BYTEA,
    -- NULL if not yet revoked
    revoked_user_certifier INTEGER,
    human INTEGER
    CONSTRAINT user_human_fkey REFERENCES human (_id) ON DELETE CASCADE
    NOT NULL,
    redacted_user_certificate BYTEA NOT NULL,
    initial_profile USER_PROFILE NOT NULL,
    -- This field is altered in an `ALTER TABLE` statement below
    -- in order to avoid cross-reference issues
    shamir_recovery INTEGER,
    -- `frozen` is just a service-side access control flag to indicate the
    -- user should not be allowed to authenticate anymore.
    -- From a data consistency point of view, it is okay to let a frozen user
    -- do anything it should normally be allowed to do.
    -- For this reason, this check is expected to be enforced loosely during
    -- authentication (so outside of the current operation actual transaction).
    frozen BOOLEAN NOT NULL DEFAULT FALSE,
    current_profile USER_PROFILE NOT NULL,
    -- NULL if no End User License Agreement has been accepted
    tos_accepted_on TIMESTAMPTZ,
    totp_setup_completed BOOLEAN NOT NULL DEFAULT FALSE,
    -- Cannot be NULL if `totp_setup_completed` is TRUE
    totp_secret BYTEA,
    -- NULL if no reset token is active
    -- Must be NULL if `totp_setup_completed` is TRUE
    totp_reset_token VARCHAR(32),
    CONSTRAINT check_totp_secret_when_setup_completed CHECK (totp_setup_completed = FALSE OR totp_secret IS NOT NULL),
    CONSTRAINT check_totp_reset_token_when_setup_completed CHECK (
        totp_setup_completed = FALSE OR totp_reset_token IS NULL
    ),

    UNIQUE (organization, user_id)
);

CREATE TABLE profile (
    _id SERIAL PRIMARY KEY,
    user_ INTEGER
    CONSTRAINT profile_user_fkey REFERENCES user_ (_id) ON DELETE CASCADE
    NOT NULL,
    profile USER_PROFILE NOT NULL,
    profile_certificate BYTEA NOT NULL,
    certified_by INTEGER NOT NULL,
    certified_on TIMESTAMPTZ NOT NULL
);


CREATE TABLE device (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT device_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    user_ INTEGER
    CONSTRAINT device_user_fkey REFERENCES user_ (_id) ON DELETE CASCADE
    NOT NULL,
    device_id UUID NOT NULL,
    device_label VARCHAR(254) NOT NULL,
    verify_key BYTEA NOT NULL,
    device_certificate BYTEA NOT NULL,
    -- NULL if certifier is the Root Verify Key
    device_certifier INTEGER
    CONSTRAINT device_device_certifier_fkey REFERENCES device (_id) ON DELETE CASCADE,
    created_on TIMESTAMPTZ NOT NULL,
    redacted_device_certificate BYTEA NOT NULL,

    UNIQUE (organization, device_id)
);

ALTER TABLE user_
ADD CONSTRAINT user_user_certifier_fkey
FOREIGN KEY (user_certifier)
REFERENCES device (_id)
ON DELETE CASCADE;

ALTER TABLE user_
ADD CONSTRAINT user_revoked_user_certifier_fkey
FOREIGN KEY (revoked_user_certifier)
REFERENCES device (_id)
ON DELETE CASCADE;

ALTER TABLE profile
ADD CONSTRAINT profile_certified_by_fkey
FOREIGN KEY (certified_by)
REFERENCES device (_id)
ON DELETE CASCADE;

-------------------------------------------------------
--  Shamir recovery
-------------------------------------------------------


CREATE TABLE shamir_recovery_setup (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT shamir_recovery_setup_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    user_ INTEGER
    CONSTRAINT shamir_recovery_setup_user_fkey REFERENCES user_ (_id) ON DELETE CASCADE
    NOT NULL,

    brief_certificate BYTEA NOT NULL,
    reveal_token VARCHAR(32) NOT NULL,
    threshold INTEGER NOT NULL,
    shares INTEGER NOT NULL,
    ciphered_data BYTEA,

    -- Added in migration 0007
    created_on TIMESTAMPTZ NOT NULL,
    deleted_on TIMESTAMPTZ,
    deletion_certificate BYTEA,

    UNIQUE (organization, reveal_token)
);


-- Makes sure that there is only one active setup per user
CREATE UNIQUE INDEX unique_active_setup ON shamir_recovery_setup (user_)
WHERE deleted_on IS NULL;


CREATE TABLE shamir_recovery_share (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT shamir_recovery_share_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,

    shamir_recovery INTEGER
    CONSTRAINT shamir_recovery_share_shamir_recovery_fkey REFERENCES shamir_recovery_setup (_id) ON DELETE CASCADE
    NOT NULL,
    recipient INTEGER
    CONSTRAINT shamir_recovery_share_recipient_fkey REFERENCES user_ (_id) ON DELETE CASCADE
    NOT NULL,

    share_certificate BYTEA NOT NULL,
    shares INTEGER NOT NULL,

    UNIQUE (organization, shamir_recovery, recipient)
);


-- Alter user table to introduce a cross-reference between user id and shamir id
ALTER TABLE user_
ADD CONSTRAINT user_shamir_recovery_fkey FOREIGN KEY (shamir_recovery)
REFERENCES shamir_recovery_setup (_id) ON DELETE CASCADE;


-------------------------------------------------------
--  Invitation
-------------------------------------------------------

CREATE TYPE INVITATION_TYPE AS ENUM ('USER', 'DEVICE', 'SHAMIR_RECOVERY');
CREATE TYPE INVITATION_DELETED_REASON AS ENUM (
    'FINISHED', 'CANCELLED', 'ROTTEN'
);

CREATE TYPE CANCELLED_GREETING_ATTEMPT_REASON AS ENUM (
    'MANUALLY_CANCELLED',
    'INVALID_NONCE_HASH',
    'INVALID_SAS_CODE',
    'UNDECIPHERABLE_PAYLOAD',
    'UNDESERIALIZABLE_PAYLOAD',
    'INCONSISTENT_PAYLOAD',
    'AUTOMATICALLY_CANCELLED'
);

CREATE TYPE GREETER_OR_CLAIMER AS ENUM (
    'GREETER',
    'CLAIMER'
);


CREATE TABLE invitation (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT invitation_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    token VARCHAR(32) NOT NULL,
    type INVITATION_TYPE NOT NULL,

    -- A more readable ordering of these columns would be:
    --
    --     -- Invitation created by either a device or a service
    --     created_by_device INTEGER REFERENCES device (_id),
    --     created_by_service_label VARCHAR(254),
    --
    --     -- Type specific fields
    --     -- Required when type=USER
    --     user_invitation_claimer_email VARCHAR(255),
    --     -- Required when type=DEVICE
    --     device_invitation_claimer INTEGER REFERENCES user_ (_id),
    --     -- Required when type=SHAMIR_RECOVERY
    --     shamir_recovery INTEGER REFERENCES shamir_recovery_setup (_id),
    --
    --     -- Other fields
    --     created_on TIMESTAMPTZ NOT NULL,
    --     deleted_on TIMESTAMPTZ,
    --     deleted_reason INVITATION_DELETED_REASON,

    -- Updated in migration 0009
    created_by_device INTEGER
    CONSTRAINT invitation_created_by_device_fkey REFERENCES device (_id) ON DELETE CASCADE,

    -- Required when type=USER
    user_invitation_claimer_email VARCHAR(255),

    created_on TIMESTAMPTZ NOT NULL,
    deleted_on TIMESTAMPTZ,
    deleted_reason INVITATION_DELETED_REASON,

    -- Required when type=SHAMIR_RECOVERY
    shamir_recovery INTEGER
    CONSTRAINT invitation_shamir_recovery_fkey REFERENCES shamir_recovery_setup (_id) ON DELETE CASCADE,

    -- Added in migration 0009
    created_by_service_label VARCHAR(254),
    -- Required when type=DEVICE
    device_invitation_claimer INTEGER
    CONSTRAINT invitation_device_invitation_claimer_fkey REFERENCES user_ (_id) ON DELETE CASCADE,

    UNIQUE (organization, token)
);

CREATE TABLE greeting_session (
    _id SERIAL PRIMARY KEY,
    invitation INTEGER
    CONSTRAINT greeting_session_invitation_fkey REFERENCES invitation (_id) ON DELETE CASCADE
    NOT NULL,
    greeter INTEGER
    CONSTRAINT greeting_session_greeter_fkey REFERENCES user_ (_id) ON DELETE CASCADE
    NOT NULL,

    UNIQUE (invitation, greeter)
);

CREATE TABLE greeting_attempt (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT greeting_attempt_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    greeting_attempt_id UUID NOT NULL,
    greeting_session INTEGER
    CONSTRAINT greeting_attempt_greeting_session_fkey REFERENCES greeting_session (_id) ON DELETE CASCADE
    NOT NULL,

    claimer_joined TIMESTAMPTZ DEFAULT NULL,
    greeter_joined TIMESTAMPTZ DEFAULT NULL,

    cancelled_reason CANCELLED_GREETING_ATTEMPT_REASON DEFAULT NULL,
    cancelled_on TIMESTAMPTZ DEFAULT NULL,
    cancelled_by GREETER_OR_CLAIMER DEFAULT NULL,

    UNIQUE (organization, greeting_attempt_id)
);

-- Makes sure that there is only one active greeting attempt per session
CREATE UNIQUE INDEX unique_active_attempt ON greeting_attempt (greeting_session)
WHERE cancelled_on IS NULL;

CREATE TABLE greeting_step (
    _id SERIAL PRIMARY KEY,
    greeting_attempt INTEGER
    CONSTRAINT greeting_step_greeting_attempt_fkey REFERENCES greeting_attempt (_id) ON DELETE CASCADE
    NOT NULL,
    step INTEGER NOT NULL,
    greeter_data BYTEA,
    claimer_data BYTEA,

    UNIQUE (greeting_attempt, step)
);


-------------------------------------------------------
--  Async Enrollment
-------------------------------------------------------

CREATE TYPE PKI_SIGNATURE_ALGORITHM AS ENUM ('RSASSA_PSS_SHA256');

-- Note this table only store leaf and intermediate certificates, since the
-- root certificates are supposed to be already known (and trusted!) by the
-- machine doing the certificate validation.
CREATE TABLE pki_x509_certificate (
    -- Using the fingerprint as primary key is convenient to handle certificate
    -- deduplication when inserting new ones.
    sha256_fingerprint BYTEA PRIMARY KEY,
    -- Reference to the issuer certificate.
    -- NULL if the certificate is self-signed or signed by an unknown certificate.
    -- In practice this means any certificate signed by a root certificate is going
    -- to have `signed_by` set to NULL.
    parent BYTEA REFERENCES pki_x509_certificate (sha256_fingerprint),
    der_content BYTEA NOT NULL
);

CREATE TYPE ASYNC_ENROLLMENT_SIGNATURE_TYPE AS ENUM ('PKI', 'OPENBAO');

CREATE TYPE ASYNC_ENROLLMENT_STATE AS ENUM ('SUBMITTED', 'ACCEPTED', 'REJECTED', 'CANCELLED');

CREATE TABLE async_enrollment (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT async_enrollment_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    enrollment_id UUID NOT NULL,

    submitted_on TIMESTAMPTZ NOT NULL,
    submit_payload BYTEA NOT NULL,
    submit_payload_requested_human_handle_email VARCHAR(254) NOT NULL,
    submit_payload_signature_type ASYNC_ENROLLMENT_SIGNATURE_TYPE NOT NULL,

    -- PKI signature fields (NULL if signature_type is OPENBAO)
    submit_payload_signature_pki_signature BYTEA,
    submit_payload_signature_pki_algorithm PKI_SIGNATURE_ALGORITHM,
    submit_payload_signature_pki_author_x509_certificate BYTEA REFERENCES pki_x509_certificate (sha256_fingerprint),

    -- OpenBao signature fields (NULL if signature_type is PKI)
    submit_payload_signature_openbao_signature TEXT,
    submit_payload_signature_openbao_author_entity_id TEXT,

    state ASYNC_ENROLLMENT_STATE NOT NULL DEFAULT 'SUBMITTED',

    -- Accept fields (NULL if not accepted)
    accepted_on TIMESTAMPTZ,
    accept_payload BYTEA,
    accept_payload_signature_type ASYNC_ENROLLMENT_SIGNATURE_TYPE,
    accept_payload_signature_pki_signature BYTEA,
    accept_payload_signature_pki_algorithm PKI_SIGNATURE_ALGORITHM,
    accept_payload_signature_pki_author_x509_certificate BYTEA REFERENCES pki_x509_certificate (sha256_fingerprint),
    accept_payload_signature_openbao_signature TEXT,
    accept_payload_signature_openbao_author_entity_id TEXT,

    -- Reject/Cancel fields
    rejected_on TIMESTAMPTZ,
    cancelled_on TIMESTAMPTZ,

    UNIQUE (organization, enrollment_id)
);

-------------------------------------------------------
--  Realm
-------------------------------------------------------


CREATE TYPE MAINTENANCE_TYPE AS ENUM ('REENCRYPTION', 'GARBAGE_COLLECTION');

CREATE TYPE REALM_STATUS AS ENUM ('AVAILABLE', 'ARCHIVED_OR_DELETION_PLANNED', 'DELETED');

CREATE TABLE realm (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT realm_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    realm_id UUID NOT NULL,
    key_index INTEGER NOT NULL,
    created_on TIMESTAMPTZ NOT NULL,
    -- AVAILABLE: the realm is active and usable (default).
    -- ARCHIVED_OR_DELETION_PLANNED: the latest RealmArchivingCertificate is ARCHIVED or DELETION_PLANNED.
    -- DELETED: the realm data has been manually deleted by a server admin.
    --
    -- Two situations in which realms can be deleted:
    -- - Realms planned for deletion by their last archiving certificate, and
    --   whose deletion date has been reached.
    -- - Orphaned realms, i.e. realms shared with users who have all been revoked.
    --
    -- Note realm deletion doesn't impact the realm's certificates as members of
    -- the realm need to fetch them to determine if the deletion is legit.
    -- Instead only encrypted data are removed from the database:
    -- - vlobs
    -- - keys bundles
    -- - keys bundle accesses (for both users and sequester services)
    status REALM_STATUS NOT NULL DEFAULT 'AVAILABLE',

    UNIQUE (organization, realm_id)
);


CREATE TYPE REALM_ROLE AS ENUM ('OWNER', 'MANAGER', 'CONTRIBUTOR', 'READER');


CREATE TABLE realm_user_role (
    _id SERIAL PRIMARY KEY,
    realm INTEGER
    CONSTRAINT realm_user_role_realm_fkey REFERENCES realm (_id) ON DELETE CASCADE
    NOT NULL,
    user_ INTEGER
    CONSTRAINT realm_user_role_user_fkey REFERENCES user_ (_id) ON DELETE CASCADE
    NOT NULL,
    -- NULL if access revocation
    role REALM_ROLE,
    certificate BYTEA NOT NULL,
    certified_by INTEGER
    CONSTRAINT realm_user_role_certified_by_fkey REFERENCES device (_id) ON DELETE CASCADE
    NOT NULL,
    certified_on TIMESTAMPTZ NOT NULL
);

CREATE TYPE REALM_ARCHIVING_CONFIGURATION AS ENUM (
    'AVAILABLE', 'ARCHIVED', 'DELETION_PLANNED'
);

CREATE TABLE realm_archiving (
    _id SERIAL PRIMARY KEY,
    realm INTEGER
    CONSTRAINT realm_archiving_realm_fkey REFERENCES realm (_id) ON DELETE CASCADE
    NOT NULL,
    configuration REALM_ARCHIVING_CONFIGURATION NOT NULL,
    -- NULL if not DELETION_PLANNED
    deletion_date TIMESTAMPTZ,
    certificate BYTEA NOT NULL,
    certified_by INTEGER
    CONSTRAINT realm_archiving_certified_by_fkey REFERENCES device (_id) ON DELETE CASCADE
    NOT NULL,
    certified_on TIMESTAMPTZ NOT NULL
);


CREATE TABLE realm_keys_bundle (
    _id SERIAL PRIMARY KEY,
    realm INTEGER
    CONSTRAINT realm_keys_bundle_realm_fkey REFERENCES realm (_id) ON DELETE CASCADE
    NOT NULL,
    key_index INTEGER NOT NULL,

    realm_key_rotation_certificate BYTEA NOT NULL,
    certified_by INTEGER
    CONSTRAINT realm_keys_bundle_certified_by_fkey REFERENCES device (_id) ON DELETE CASCADE
    NOT NULL,
    certified_on TIMESTAMPTZ NOT NULL,
    key_canary BYTEA NOT NULL,
    -- Note `keys_bundle` is set to an empty buffer if the realm has been deleted
    -- This is because this info is not part of the ream key rotation certificate
    -- (realm deletion doesn't impact certificates).
    keys_bundle BYTEA NOT NULL,

    UNIQUE (realm, key_index)
);


CREATE TABLE realm_keys_bundle_access (
    _id SERIAL PRIMARY KEY,
    realm INTEGER
    CONSTRAINT realm_keys_bundle_access_realm_fkey REFERENCES realm (_id) ON DELETE CASCADE
    NOT NULL,
    user_ INTEGER
    CONSTRAINT realm_keys_bundle_access_user_fkey REFERENCES user_ (_id) ON DELETE CASCADE
    NOT NULL,
    realm_keys_bundle INTEGER
    CONSTRAINT realm_keys_bundle_access_realm_keys_bundle_fkey REFERENCES realm_keys_bundle (_id) ON DELETE CASCADE
    NOT NULL,

    access BYTEA NOT NULL,

    -- Updated in migration 0010
    -- There is two scenarios where a keys bundle access is provided:
    -- - During key rotation, in which each member of the realm got a new access.
    -- - When sharing with a user, in which case only he got a new access.
    --
    -- In practice this means there can be multiple accesses for a given user and
    -- keys bundle pair, but only the most recent is used.
    --
    -- However we still want to keep the others accesses in database (instead of
    -- just overwriting everything but the last one), given:
    -- - It allows simple recovery in case of a bug/malicious client trying to
    --   share with invalid accesses.
    -- - A realm export contains all known accesses so they can all be tried when
    --   decrypting data.
    --
    -- NULL if the keys bundle access comes from a key rotation.
    from_sharing INTEGER REFERENCES realm_user_role (_id)
);


-- TODO: Replace this by a `UNIQUE NULLS NOT DISTINCT` once we upgrade to PostgreSQL 15
CREATE UNIQUE INDEX realm_keys_bundle_access_index_from_sharing_not_null
ON realm_keys_bundle_access (
    realm, user_, realm_keys_bundle, from_sharing
) WHERE from_sharing IS NOT NULL;
CREATE UNIQUE INDEX realm_keys_bundle_access_index_from_sharing_null
ON realm_keys_bundle_access (
    realm, user_, realm_keys_bundle
) WHERE from_sharing IS NULL;


CREATE TABLE realm_sequester_keys_bundle_access (
    _id SERIAL PRIMARY KEY,
    sequester_service INTEGER
    CONSTRAINT realm_sequester_keys_bundle_access_sequester_service_fkey REFERENCES sequester_service (
        _id
    ) ON DELETE CASCADE
    NOT NULL,
    realm_keys_bundle INTEGER
    CONSTRAINT realm_sequester_keys_bundle_access_realm_keys_bundle_fkey REFERENCES realm_keys_bundle (
        _id
    ) ON DELETE CASCADE
    NOT NULL,

    access BYTEA NOT NULL,

    realm INTEGER
    CONSTRAINT realm_sequester_keys_bundle_access_realm_fkey REFERENCES realm (_id) ON DELETE CASCADE
    NOT NULL,

    UNIQUE (sequester_service, realm_keys_bundle)
);


CREATE TABLE realm_name (
    _id SERIAL PRIMARY KEY,
    realm INTEGER
    CONSTRAINT realm_name_realm_fkey REFERENCES realm (_id) ON DELETE CASCADE
    NOT NULL,
    realm_name_certificate BYTEA NOT NULL,
    certified_by INTEGER
    CONSTRAINT realm_name_certified_by_fkey REFERENCES device (_id) ON DELETE CASCADE
    NOT NULL,
    certified_on TIMESTAMPTZ NOT NULL
);


-------------------------------------------------------
--  Vlob
-------------------------------------------------------

CREATE TABLE vlob_atom (
    _id SERIAL PRIMARY KEY,
    realm INTEGER
    CONSTRAINT vlob_atom_realm_fkey REFERENCES realm (_id) ON DELETE CASCADE
    NOT NULL,
    key_index INTEGER NOT NULL,
    vlob_id UUID NOT NULL,
    version INTEGER NOT NULL,
    blob BYTEA NOT NULL,
    size INTEGER NOT NULL,
    author INTEGER
    CONSTRAINT vlob_atom_author_fkey REFERENCES device (_id) ON DELETE CASCADE
    NOT NULL,
    created_on TIMESTAMPTZ NOT NULL,
    -- NULL if not deleted
    deleted_on TIMESTAMPTZ,

    UNIQUE (realm, vlob_id, version)
);


CREATE TABLE realm_vlob_update (
    _id SERIAL PRIMARY KEY,
    realm INTEGER
    CONSTRAINT realm_vlob_update_realm_fkey REFERENCES realm (_id) ON DELETE CASCADE
    NOT NULL,
    index INTEGER NOT NULL,
    vlob_atom INTEGER
    CONSTRAINT realm_vlob_update_vlob_atom_fkey REFERENCES vlob_atom (_id) ON DELETE CASCADE
    NOT NULL,

    UNIQUE (realm, index)
);


-------------------------------------------------------
--  Block
-------------------------------------------------------


CREATE TABLE block (
    _id SERIAL PRIMARY KEY,
    block_id UUID NOT NULL,
    realm INTEGER
    CONSTRAINT block_realm_fkey REFERENCES realm (_id) ON DELETE CASCADE
    NOT NULL,
    author INTEGER
    CONSTRAINT block_author_fkey REFERENCES device (_id) ON DELETE CASCADE
    NOT NULL,
    size INTEGER NOT NULL,
    created_on TIMESTAMPTZ NOT NULL,
    -- NULL if not deleted
    deleted_on TIMESTAMPTZ,
    key_index INTEGER NOT NULL,

    UNIQUE (realm, block_id)
);


-- Only used if we store blocks' data in database
CREATE TABLE block_data (
    _id SERIAL PRIMARY KEY,
    -- No reference with organization&block tables given this table
    -- should stay isolated
    organization_id VARCHAR NOT NULL,
    block_id UUID NOT NULL,
    data BYTEA NOT NULL,

    UNIQUE (organization_id, block_id)
);


-------------------------------------------------------
-- Topic
-------------------------------------------------------

CREATE TABLE common_topic (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT common_topic_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    last_timestamp TIMESTAMPTZ NOT NULL,
    UNIQUE (organization)

);

CREATE TABLE sequester_topic (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT sequester_topic_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    last_timestamp TIMESTAMPTZ NOT NULL,
    UNIQUE (organization)
);

CREATE TABLE shamir_recovery_topic (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT shamir_recovery_topic_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    last_timestamp TIMESTAMPTZ NOT NULL,
    UNIQUE (organization)
);

CREATE TABLE realm_topic (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT realm_topic_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    realm INTEGER
    CONSTRAINT realm_topic_realm_fkey REFERENCES realm (_id) ON DELETE CASCADE
    NOT NULL,
    last_timestamp TIMESTAMPTZ NOT NULL,
    UNIQUE (organization, realm)
);


-------------------------------------------------------
--  TOTP
-------------------------------------------------------


CREATE TABLE totp_opaque_key (
    _id SERIAL PRIMARY KEY,
    user_ INTEGER
    CONSTRAINT totp_opaque_key_user_fkey REFERENCES user_ (_id) ON DELETE CASCADE
    NOT NULL,
    opaque_key_id UUID NOT NULL UNIQUE,
    opaque_key BYTEA NOT NULL,
    -- Throttle fields for rate-limiting OTP attempts
    last_failed_attempt TIMESTAMPTZ,
    failed_attempts INTEGER NOT NULL DEFAULT 0
);


-------------------------------------------------------
--  Cryptpad
-------------------------------------------------------

CREATE TABLE cryptpad_session (
    _id SERIAL PRIMARY KEY,
    organization INTEGER
    CONSTRAINT cryptpad_session_organization_fkey REFERENCES organization (_id) ON DELETE CASCADE
    NOT NULL,
    document_id UUID NOT NULL,
    author INTEGER
    CONSTRAINT cryptpad_session_author_fkey REFERENCES device (_id) ON DELETE CASCADE
    NOT NULL,
    created_on TIMESTAMPTZ NOT NULL,
    key_index INTEGER NOT NULL,
    encrypted_view_key BYTEA NOT NULL,
    -- NULL if the session has been created by a user without write
    -- access on the realm (hence making the session read-only).
    encrypted_edit_key BYTEA,
    UNIQUE (organization, document_id)
);


-------------------------------------------------------
--  Editics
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
-------------------------------------------------------

CREATE TABLE migration (
    _id INTEGER PRIMARY KEY,
    name VARCHAR(256) NOT NULL UNIQUE,
    applied TIMESTAMPTZ NOT NULL
);
