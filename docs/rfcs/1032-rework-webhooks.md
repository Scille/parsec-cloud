<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS -->

# Rework server Webhook

## Overview

Improve current webhook setup

## Background & Motivation

The server can be configured to use webhooks (send a POST request to a remote server) to notify something somewhere.

But:

- The events sent are limited to only `on-organization-bootstrapped` (ignoring Sequester events)
- We currently do not use them neither during testing nor in production (nor clients that we know of).
- It's not easily extensible, we can only configure `PARSEC_ORGANIZATION_BOOTSTRAP_WEBHOOK`
- It's not documented in OpenAPI
- The webhook cannot be authenticated

## Goals and Non-Goals

- Simplify webhook configuration
- Provide OpenAPI documentation of available webhooks
- Simplify extending webhook
- Provides test for webhook
- Provide authentication to webhook events

## Design

- Replace `PARSEC_ORGANIZATION_BOOTSTRAP_WEBHOOK` with `PARSEC_WEBHOOK_URL` (Simplify configuration)
- Add a `type` field to current existing webhook body (Allow server to send different event on the same URL)
- Define Pydantic models (notably for sequester webhook Body + expected response)

### Document Webhooks in OpenAPI

FastAPI provides a simple way to document them:

<https://fastapi.tiangolo.com/advanced/openapi-webhooks/#an-app-with-webhooks>

### Authenticating Webhook Events

The webhook events will be authenticated via an HMAC based system.

- Add the configuration `PARSEC_WEBHOOK_HMAC_KEY`
- Add the header `Webhook-Signature` following [Generating HMAC Signature](#generating-hmac-signature)
- When configuring a sequester service, the server generated a dedicated secret key for it

#### Generating HMAC Signature

The webhook signature use HMAC to provide integrity & authentication check

```python
def gen_signature_header_value(secret_key: bytes, now: DateTime, body: bytes) -> str:
  timestamp: int = now.as_timestamp_micros()
  to_sign = fb"{timestamp}.{body}"
  signature = hmac.digest(secret_key, to_sign, hashlib.sha256()).digest()
  return f"t={timestamp},HMAC-SHA256=" + base64.b64encode(signature, padded=False)
```

Verify the signature:

```python
def is_webhook_signature_valid(secret_key: bytes, header_value: bytes, body: bytes) -> Literal[tuple[False, None]] | tuple[bool, datetime]:
  timestamp: int | None = None
  signature_sha256: bytes | None = None

  for value in header_value.split(','):
    header, value = value.split_once('=')
    match header:
      case b"t":
        timestamp = int(value)
      case b"HMAC-SHA256":
        signature_sha256 = base64.d64decode(value, padded=False)
      case _:
        pass

  if timestamp is None or signature_sha256 is None:
    return (False, None)

  to_sign = fb"{timestamp}.{body}"
  expected = hmac.digest(secret_key, to_sign, hashlib.sha256()).digest()
  return (hmac.compare_digest(signature_sha256, expected), timestamp)
```

> [!NOTE]
> What is left out of the check is verifying if `timestamp` is within the ballpark of the request (not too old / early)

## Operation

- The server will need to be configured with a securely generated `PARSEC_WEBHOOK_HMAC_KEY`
- Rename `PARSEC_ORGANIZATION_BOOTSTRAP_WEBHOOK` to `PARSEC_WEBHOOK_URL`

## Remarks & Open Questions

- We rename the config `PARSEC_ORGANIZATION_BOOTSTRAP_WEBHOOK` to `PARSEC_WEBHOOK_URL` to convey the idea the provided URL will receive more than one event type (e.g. `org-config-updated`)
- The webhook authentication is inspired by [stripe](https://docs.stripe.com/webhooks#webhook-endpoint-def)
