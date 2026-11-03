<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS -->

# RFC 1033: Tracking organization and workspace user access

## Overview

This RFC outlines a lightweight mechanism to monitor user and device activity across Parsec
organizations and workspaces without leaking metadata or organizational structures.

## Background & Motivation

Administrators and workspace owners need visibility into inactive users and abandoned devices
to mitigate security risks. Tracking requires capturing the most recent organization
authentication and workspace access timestamps.

Two pieces of information are particularly interesting to this aim:

- The last time a user accessed an organization (i.e. authenticated with the server)
- The last time a user opened or interacted with a specific workspace

Note that since the concept of session does not exist in Parsec, every time a user *authenticates*
with the server can be considered as an access to the given organization (regardless of the specific
RPC route requested).

## Goals

- Implement lightweight tracking for recent organization and workspace accesses.
- Provide a secure API to retrieve activity metrics without exposing sensitive metadata.

## Design

This RFC proposes an ad-hoc component responsible for tracking users' most recent access to an
organization or a workspace. This integrates natively with Parsec's signed-request authentication
mechanism and ensures activity metrics are immediately queryable on the server without external
infrastructure. It combines server-side authentication tracking with lightweight, declarative
client-side reporting for workspace access.

To minimize database write amplification and to maintain Parsec's zero-trust privacy guarantees, the
design relies on coarse timestamp bucketing, client-side debouncing, in-memory server deduplication,
and atomic PostgreSQL upsert into a single table.

See the other ruled-out alternatives in [Alternatives Considered](#alternatives-considered).

### Scope & information boundary

This component strictly tracks **last-seen timestamps** per (organization, user, device) and
(organization, user, device, realm) to identify inactive accounts and abandoned devices.

- **No client fingerprinting or location metadata**: HTTP `User-Agent`, Parsec client version, and
  IP addresses are intentionally excluded to avoid leaking device fingerprints or user locations.
  Device identification relies strictly on the enrolled Device ID.
- **No historical connection logs**: Only the latest timestamp is stored per key (overwritten in
  place), avoiding unbounded table growth and retention cleanup jobs.
- **Future observability**: Detailed connection histories, IP/client-version audit logs, and
  time-series usage metrics are out of scope and delegated to future OpenTelemetry instrumentation.

### Privacy-preserving timestamp granularity

To mitigate traffic-analysis and timing-correlation attacks across workspaces, exact request
timestamps are not stored. Instead, timestamps are truncated (rounded down) to a coarse time bucket
(e.g., 1-hour windows, such as 2026-12-10T09:00:00Z) before buffering.

Hourly granularity provides sufficient resolution to identify inactive users over weeks and months
while preventing fine-grained behavioral profiling.

### The `user_activity` component

A new `user_activity` component is added to the server and triggered from two sources:

1. Organization access (server-side): invoked immediately after a successful `authenticated_auth` handshake.
2. Workspace access (client-declared RPC): invoked when the client explicitly reports that a user
   opened or interacted with a workspace in the UI.

To avoid overloading PostgreSQL on high-frequency RPC requests, the component buffers events in an
in-memory map and flushes updates periodically.

```mermaid
flowchart TD
    A("`**auth**<br>component`") -->|authenticated_auth OK| U("`**user_activity**<br>component`")
    CLIENT["`**Client app**<br>(debounced ws open)`"] -->|report_workspace_access RPC API| U
    U --> CACHE["In-memory cache<br>(deduplicated & bucketed)"]
    CACHE -->|periodic / threshold flush| DB[(PostgreSQL DB<br>user_last_seen)]
    subgraph server
        A
        U
        CACHE
    end
```

### Tracking organization access

Authentication is performed early during authenticated RPC handling (see `authenticated_api` in
`server/parsec/asgi/rpc.py`). The handshake consists of:

1. HTTP header parsing (`_parse_auth_headers_or_abort`)
2. HTTP body parsing (`_rpc_get_body_with_limit_check`)
3. Parsec signature verification (`backend.auth.authenticated_auth`)

If all steps succeed, the handshake is complete and the RPC operation is invoked.

> [!IMPORTANT]
> The `user_activity` component must be notified immediately after a successful
> `authenticated_auth` handshake, recording an entry with `realm = NULL`.

### Tracking workspace access

Workspace interactions fall into two categories: metadata operations on the workspace itself
(create, rename, share, archive) and data operations on workspace contents (vlob / blocks
operations). Metadata operations are already auditable via workspace certificates.

Server-side vlob or block fetches cannot reliably measure workspace access:

- **False positives**: Clients eagerly prefetch workspace certificates and vlobs upon login even
  when the user never opens the workspace.
- **False negatives**: Once synced locally, clients rely on local caches and SSE updates; reading
  an unchanged workspace generates zero server-side data requests.

Instead, workspace access is tracked via explicit, client-side declarative reporting:

1. **Client trigger & debouncing**: When a user explicitly opens or interacts with a workspace in
   the Parsec client application, the client calls a dedicated authenticated RPC
   (`report_workspace_access`). The client debounces these calls locally (e.g., at most once per
   time bucket per workspace) to avoid unnecessary network traffic.
2. **Server validation**: Upon receiving `report_workspace_access`, the server verifies that the
   authenticated user has active access to the specified realm (via workspace share/certificate
   checks) before notifying `user_activity`.

### Storage strategy: buffering & unified PostgreSQL table

To minimize database writes while supporting multi-worker deployments, the `user_activity` component
buffers updates in memory:

1. **In-memory deduplication & suppression**: The cache maps `(organization, user, device, realm)`
   (where `realm` may be `NULL`) to the latest bucketed timestamp. If a key was already flushed to
   PostgreSQL for the current time bucket, subsequent hits within the same window are skipped
   without re-queuing a write.
2. **Bounded memory & flush triggers**: Buffered entries are flushed every `X` seconds (e.g. `60s`),
   or immediately if the buffer reaches a maximum entry threshold (e.g. `10K` entries).
3. **Graceful shutdown**: remaining buffered entries are flushed on ASGI lifespan shutdown before a
   server worker exits.

#### Unified PostgreSQL schema

A single `user_last_seen` table stores both organization-level `(realm IS NULL`) and workspace-level
(`realm IS NOT NULL`) timestamps:

```sql
CREATE TABLE user_last_seen (
    _id SERIAL PRIMARY KEY,
    organization INTEGER NOT NULL REFERENCES organization (_id) ON DELETE CASCADE,
    user_ INTEGER NOT NULL REFERENCES user_ (_id) ON DELETE CASCADE,
    device INTEGER NOT NULL REFERENCES device (_id) ON DELETE CASCADE,
    realm INTEGER NULL REFERENCES realm (_id) ON DELETE CASCADE,
    last_seen_at TIMESTAMPTZ NOT NULL,
    -- Ensures atomic `ON CONFLICT` upsert work uniformly whether realm is NULL or populated
    UNIQUE NULLS NOT DISTINCT (organization, user_, device, realm)
);

CREATE INDEX idx_user_last_seen_org_realm ON user_last_seen (organization, realm) WHERE realm IS NOT NULL;
```

> [!NOTE]
> `UNIQUE NULLS NOT DISTINCT` is a PostgreSQL 15+ option that makes a unique constraint or index
> treat `NULL` values as equal, preventing duplicate rows with the same constrained values—including
> matching `NULL`s. Without it, PostgreSQL treats `NULL`s as distinct by default, so multiple `NULL`
> values are allowed.

#### Deriving `last_seen_at`

To derive **organization `last_seen_at`**, a user/ device most recent activity is queried as
`MAX(last_seen_at)` across all rows matching `(organization, user_)`, thus covering both
`realm IS NULL` and any workspace access.

To derive **workspace `last_seen_at`**, it can be filtered directly from the table fields.

#### Atomic multi-instance upsert

Because multiple server instances may flush independently, write should use `GREATEST()` so
out-of-order flushes never overwrite a newer timestamp with an older one:

```sql
INSERT INTO user_last_seen (organization, user_, device, realm, last_seen_at)
VALUES ($1, $2, $3, $4, $5)
ON CONFLICT (organization, user_, device, realm)
DO UPDATE SET last_seen_at = GREATEST(user_last_seen.last_seen_at, EXCLUDED.last_seen_at);
```

### Protocol to report & retrieve user accesses

Three authenticated RPC commands are introduced:

1. `realm_report_access`: Client-side declarative notification when a user opens a workspace.
2. `realm_get_access`: Workspace-scoped retrieval for Workspace Owners and Managers.
3. `organization_get_access`: Organization-wide retrieval for Organization Administrators.

#### `realm_report_access`

Called by the client UI (debounced to at most once per time bucket per realm) when a user explicitly
opens or interacts with a workspace.

```json5
[
    {
        "major_versions": [
            5
        ],
        "cmd": "realm_report_access",
        "req": {
            "fields": [
                {
                    "name": "realm_ids",
                    "type": "List<VlobID>"
                }
            ]
        },
        "reps": [
            {
                "status": "ok"
            },
            {
                // The authenticated user is not a member of the realm or the realm does not exist
                "status": "author_not_allowed"
            }
        ]
    }
]
```

> [!NOTE]
> **Server vs client timestamping**: we will stick with sending a flat list of `realm_ids` and
> generating timestamps on the server upon receipt, rather than having the client report
> `(realm_id, timestamp)` pairs. Rationale:
>
> - **Sufficient precision**: The primary goal is tracking inactive users over broader timeframes,
> so exact client-side event timestamps are unnecessary. Server arrival time provides enough
> accuracy for this use case.
> - **Reduced client complexity**: Reporting client-side timestamps forces the client to handle
> validation failures and bad outcomes caused by clock skew or malformed data (e.g., deciding
> whether to retry, drop, or clamp rejected payloads). Keeping timestamping on the server eliminates
> this error-handling overhead.

#### `realm_get_access`

Returns per-device and rolled-up `last_seen_at` timestamps for all non-revoked members of a specific
workspace. Restricted to users holding an `OWNER` or `MANAGER` role on the target realm.

```json5
[
    {
        "major_versions": [
            5
        ],
        "cmd": "realm_get_access",
        "req": {
            "fields": [
                {
                    "name": "realm_id",
                    "type": "VlobID"
                }
            ]
        },
        "reps": [
            {
                "status": "ok",
                "fields": [
                    {
                        "name": "users",
                        "type": "List<UserAccessItem>"
                    }
                ]
            },
            {
                // Only users with OWNER or MANAGER role on the realm can use this command
                "status": "author_not_allowed"
            }
        ],
        "nested_types": [
            {
                "name": "UserAccessItem",
                "fields": [
                    {
                        "name": "user_id",
                        "type": "UserID"
                    },
                    {
                        // Most recent activity timestamp across all devices of this user in the realm
                        "name": "last_seen_at",
                        "type": "Optional<DateTime>"
                    },
                    {
                        "name": "devices",
                        "type": "List<DeviceAccessItem>"
                    }
                ]
            },
            {
                "name": "DeviceAccessItem",
                "fields": [
                    {
                        "name": "device_id",
                        "type": "DeviceID"
                    },
                    {
                        "name": "last_seen_at",
                        "type": "DateTime"
                    }
                ]
            }
        ]
    }
]
```

> [!NOTE]
> Why `last_seen_at` is `Optional<DateTime>` at the user level (but required on devices)?
>
> - User level (`Optional<DateTime>`): A user can be added to a workspace without ever having opened that workspace yet
> (or before this feature was deployed).
> - Device level (`DateTime`): A `DeviceAccessItem` is only populated when an entry exists in `user_last_seen` for that
> device (so it always has a timestamp). If a user has never logged in on any device, their devices list is simply
> empty (`[]`) and their user-level `last_seen_at` is null.
>
> In the end, this can be adapted during the implementation stage (e.g. if we also want to list enrolled devices that
> have never connected, `DeviceAccessItem.last_seen_at` should be `Optional<DateTime>` too).

#### `organization_get_access`

Returns organization-wide activity across all non-revoked users and devices (computed as
`MAX(last_seen_at)` across both realm IS NULL authentication handshakes and workspace access
reports). Restricted to users with the `ADMIN` profile.

```json5
[
    {
        "major_versions": [
            5
        ],
        "cmd": "organization_get_access",
        "req": {},
        "reps": [
            {
                "status": "ok",
                "fields": [
                    {
                        "name": "users",
                        "type": "List<UserAccessItem>"
                    }
                ]
            },
            {
                // Only users with ADMIN profile can use this command
                "status": "author_not_allowed"
            }
        ],
        "nested_types": [
            {
                "name": "UserAccessItem",
                "fields": [
                    {
                        "name": "user_id",
                        "type": "UserID"
                    },
                    {
                        // Most recent activity timestamp across all devices and realms in the organization
                        "name": "last_seen_at",
                        "type": "Optional<DateTime>"
                    },
                    {
                        "name": "devices",
                        "type": "List<DeviceAccessItem>"
                    }
                ]
            },
            {
                "name": "DeviceAccessItem",
                "fields": [
                    {
                        "name": "device_id",
                        "type": "DeviceID"
                    },
                    {
                        "name": "last_seen_at",
                        "type": "DateTime"
                    }
                ]
            }
        ]
    }
]
```

> [!NOTE]
> The `last_seen_at` type can be adapted during the implementation stage to either
> `Optional<DateTime>` or `DateTime` depending on what we want to report
> (see note above in `realm_get_access`).

#### Inclusion in administrative exports

To help administrators audit inactive accounts alongside user and workspace inventories (see
[#13598](https://github.com/Scille/parsec-cloud/issues/13598),
[#13599](https://github.com/Scille/parsec-cloud/issues/13599) and
[#13612](https://github.com/Scille/parsec-cloud/issues/13612)),
the rolled-up `last_seen_at` field (`Optional<DateTime>`) should also be exposed in organization
user exports and workspace member exports.

> [!NOTE]
> The exact field names and shared nested types (`UserAccessItem`, `DeviceAccessItem`) may be adjusted
> during implementation to deduplicate schema definitions across `organization_get_access` and
> `realm_get_access`.

## Alternatives Considered

### Server-side workspace data interception (vlob / block operations)

Tracking workspace access purely on the server by hooking into vlob or block read/write operations
was considered and ruled out because server-side tracking does not accurately reflect user engagement:

- **False positives on login**: Parsec clients eagerly prefetch workspace certificates and vlobs
  upon authentication—even for workspaces the user never opens.
- **False negatives on cached reads**: Once synced locally, clients rely on local caches and SSE for
  updates, generating zero data fetch requests when a user reads an unchanged workspace.
- **Blind spot for read-only users**: Restricting tracking to write operations (`vlob_create`,
  `vlob_update`) would falsely mark active readers as inactive.

### OpenTelemetry (OTel)

[OpenTelemetry](https://opentelemetry.io/docs/what-is-opentelemetry/) is an observability framework,
a set of standards and tools for collecting telemetry and sending it to a monitoring service.
It provides vendor-neutral instrumentation and requires an observability infrastructure to be
deployed alongside the application that is being monitored.

```mermaid
flowchart LR;
    A("Application (Parsec Server)") -->|OTel| B("Observability backend (storage)");
    B <-->|queries| C(Observability frontend);
```

The main issue with this approach is the increased complexity as it relies on external
infrastructure on which Parsec would need to be data producer/consumer. OTel remains a candidate
for future historical audit logs, just not for this minimal inactivity table.

### Dedicated tools (Audit Logs / IAM)

There are dedicated tools to address security and compliance (such as SOC2/GDPR audit reports):

- Identity Providers (IdPs) like Auth0 or Keycloak, already natively log the `last_login` and provide webhooks or APIs
  to retrieve this information.

- Audit Log Frameworks, like OpenOS, WorkOS (Audit Logs), or Retraced allows to integrate immutable and exportable
  access logs for B2B customers.

These tools are incompatible with Parsec's decentralized cryptographic and signed-request authentication model.

### Distributed cache (Redis)

Using an external distributed cache such as Redis to aggregate activity across multiple server instances before
persisting to PostgreSQL was considered.

While a shared cache avoids per-worker buffering, it introduces an external infrastructure dependency and additional
operational complexity. Because `last_seen_at` timestamps are bucketed hourly and merged atomically in PostgreSQL via
`ON CONFLICT ... DO UPDATE SET last_seen_at = GREATEST(...)`, per-worker in-memory caches combined with ASGI shutdown
flushes provide eventual consistency across multiple server instances without requiring Redis.

### Time-series database (TSDB)

Storing full connection logs in a dedicated time-series database (such as TimescaleDB or InfluxDB) instead of
overwriting a single timestamp in PostgreSQL was also considered.

While a TSDB handles time-bucketed ingestion and retention policies efficiently, introducing and operating a
specialized storage engine adds significant deployment complexity just to identify inactive accounts.
Maintaining a single overwritten `last_seen_at` row per entity-device pair in PostgreSQL requires zero new
infrastructure, while historical telemetry remains delegated to future OpenTelemetry instrumentation.

## Operations

Operates natively on existing PostgreSQL storage with zero external dependencies (such as Redis)
or long-term background cleanup tasks.

## Privacy & Compliance

IP addresses and deep organizational charting data are excluded. Access to timestamps is strictly
scoped: organization-level logs are restricted to admins, and workspace logs to authorized
owners/managers.

## Risks

### In-memory cache loss on ungraceful crash

If a server worker is killed abruptly (e.g., SIGKILL or OOM) before a periodic or shutdown flush
completes, activity within the current flush window (up to `X` seconds) is lost. Because timestamps
are bucketed hourly and used to detect multi-week inactivity, losing a few seconds of events is
acceptable.

### Trust boundary of client-declared workspace access

Because `report_workspace_access` relies on the client to report when workspaces are opened, a
modified or third-party client can omit reports (appearing inactive while reading cached data) or
spoof reports for workspaces it already has access to. Because this mechanism is intended for
administrative hygiene (identifying inactive users), not as a tamper-proof forensic audit log, this
is acceptable.

### Offline client usage

Users working strictly offline with cached data will not generate organization or workspace activity
until their client reconnects and authenticates. Administrators should account for expected offline
periods when defining inactivity thresholds.

### Metadata correlation

Even without workspace names, IP addresses, or `User-Agent` strings, associating users with `realm`
IDs and timestamps exposes workspace membership graphs and coarse activity windows to the server.
Hourly timestamp bucketing and `ON DELETE CASCADE` cleanup mitigate, but do not eliminate, this
exposure.

## Remarks & open questions

### Should we track pre-auth activity?

Probably not. Device information is not available before auth so is not useful from a business-logic
perspective. Besides, tracking pre-auth probably fall in the observability domain (OTel).

### Should we track failed auth activity (login *attempts*)?

Authentication may fail for several reasons (organization not found or expired, user or device not
found, user revoked or frozen, ToS not accepted, invalid token) but device information is sometimes
available depending on the specific outcome. Therefore, it might make sense to track this activity
(`last_login_attempt_at`) whenever it can be uniquely associated with the user.

That said, it is usually interesting to have access to all history of login attempts (not just the
most recent one) so this seems to fall out of scope for this RFC.

If Parsec server comes to support OTel, this information could be tracked which would enable the
collector to use it as it sees fits.

### Should we track activity on *anonymous* or *invite* routes?

Not useful from a business-logic perspective since this activity cannot be associated with a
specific user (except maybe invite). Besides, no sensitive information is available through these
routes.

Similar to tracking pre-auth activity, this seem more related to the observability domain (OTel).
