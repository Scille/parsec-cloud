<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS -->

# RFC 1006 : `encryption_algorithm` & `hash_algorithm` fields

> [!NOTE]
> Unlike what's usually done, this RFC is written after the implementation has been done.

## Overview

This fields are specified in RealmKeyRotationCertificate (see `realm_key_rotation_certificate.json5` and [RFC-1005](<1005-realm-key-rotation.md>).
)

## Background & Motivation

We want to explicit the algorithms used for key rotation and we want to allow future evolutions.

## Design

- `SecretKeyAlgorithm` has one possible values: `XSALSA20-POLY1305`. This is libsodium kdf key derivation + libsodium secretbox encryption
    1) Blake2b to derivate the key (using the document ID as subkey seed)
    2) XSalsa20 for encryption
    3) Poly1305 for MAC
- `HashAlgorithm` has one possible value: `SHA256`.

## Alternatives Considered

## Operations

## Security/Privacy/Compliance

## Risks

## Remarks & Open Questions

This will allow to switch to Chacha20-Poly1305 given it is a more scrutinized algorithm with audited implementations.

Chacha20 is recommended by ANSSI (see https://messervices.cyber.gouv.fr/documents-guides/anssi-guide-mecanismes-crypto-3.00.pdf P2.1.2.2)
