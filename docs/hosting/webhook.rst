.. Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

.. cspell:words mathbin

.. only:: fr

   |english-only|

.. _doc_hosting_webhook:

=======
Webhook
=======

The Parsec server is able to send webhooks to notify another server about some events.
The server sends HTTP Post request with a JSON payload containing the webhook data.

.. version-added:: 3.12

   The webhook events are now documented in OpenAPI

Configuring the server to send Webhook Events
=============================================

To enable webhook you need to configure 2 things:

- ``PARSEC_WEBHOOK_URL`` (or its option ``--webhook-url``) to the HTTP endpoint to send webhook events to (the consumer)
- ``PARSEC_WEBHOOK_HMAC_KEY`` to a shared secret key between this server (the producer) and the consumer.

  .. code-block:: bash

     export PARSEC_WEBHOOK_HMAC_KEY=$(openssl rand 32 | base64)

  That key is used to allow :ref:`authenticating webhook events <doc_hosting_webhook_auth_events>`

.. _doc_hosting_webhook_auth_events:

Authenticating a Webhook Events
===============================

To authenticate events, the server use ``PARSEC_WEBHOOK_HMAC_KEY`` key to generate a signature.

How the Webhook Signature is Generated
--------------------------------------

The signature is generated like so:

#. Get the current timestamp with microsecond
#. Generate the payload to sign:

   - Convert the timestamp to string
   - Concatenate the bytes ``.``
   - Concatenate the HTTP body (i.e. the event JSON payload)


   .. math::

      payload = timestamp \mathbin{\Vert} "." \mathbin{\Vert} body

#. Generate the HMAC-SHA256 signature using the key and payload to sign:

   .. math::

      signature = hmac_{sha256}(key, payload)

#. Then we can generate the header ``Webhook-Signature`` that is added to the HTTP request headers to every webhook events (outside of sequester events):

   .. code-block:: python

      f"t={timestamp},HMAC-SHA256={base64.b64encode(signature).decode()}"


The above can be summarized to the following Python code:

.. literalinclude:: ../../server/parsec/webhooks.py
   :pyobject: generate_signature_header
   :lineno-match:

How to Verify the Webhook Signature
-----------------------------------

The server will send you an HTTP request like so:

.. code-block:: HTTP

   POST /webhooks HTTP/1.1
   host: example.com
   accept: */*
   accept-encoding: gzip, deflate, zstd
   connection: keep-alive
   user-agent: python-httpx/0.28.1
   content-type: application/json
   webhook-signature: t=1797424316186006,HMAC-SHA256=/UNUzAIgTkYUlFqz0xZEUY0O0SSYuIqd3AXS4arPz+A=
   content-length: 81

   {"type":"user-created","organization_id":"TestbedOrg1","user_profile":"OUTSIDER"}

To verify the signature, do the following:

#. Parse ``Webhook-Signature`` HTTP header to extract the following:

   - The timestamp value identified by the header ``t`` (keep it as a string for the verification)
   - The signature value identified by the header ``HMAC-SHA256`` (need to be decoded from base64)

   .. tip::

      In the future, we may add other signature algorithm.
      Your implementation should expect extra values.

#. Retrieve the HTTP raw body
#. Prepare the payload to sign (concatenate the timestamp with the body using ``.`` as separator)

   .. math::

      payload = timestamp \mathbin{\Vert} "." \mathbin{\Vert} body

#. Do the signature on your own

   .. math::

      expected = hmac_{sha256}(key, payload)

#. Compare the header signature with your computed value.

   Use constant time comparaison operator like ``hmac.compare_digest()`` or ``CRYPTO_memcmp()``:

   .. code-block:: python

      hmac.compare_digest(header_signature, expected_signature)

The above can be summarized into the following python function:

.. literalinclude:: ../../server/tests/common/webhook.py
   :pyobject: verify_signature
   :lineno-match:

Limit Replay Attacks
^^^^^^^^^^^^^^^^^^^^

The header ``Webhook-Signature`` also provide a timestamp (the ``t=`` value) that is verified alongside the body of the request.

.. caution::

   The timestamp value is in microsecond format not in second, be cautious when converting the value to a date time object.

Use that value to compare it with your own clock and accept requests that are in an acceptable ballpark (not too old, not too early).
