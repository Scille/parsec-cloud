# Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

from __future__ import annotations

import json
import re
from types import FunctionType
from typing import Any, get_args

import pytest
from pydantic import TypeAdapter, ValidationError

from parsec.editics_protocol import (
    EditicsClientEvent,
    EditicsClientEventAdapter,
    EditicsClientEventAuth,
    EditicsClientEventAuthChangesAck,
    EditicsClientEventClose,
    EditicsClientEventCursor,
    EditicsClientEventGetLock,
    EditicsClientEventGetMessages,
    EditicsClientEventIsSaveLock,
    EditicsClientEventMessage,
    EditicsClientEventParsecPersistOutcome,
    EditicsClientEventParsecRequestPersist,
    EditicsClientEventSaveChanges,
    EditicsClientEventUnLockDocument,
    EditicsClientEventUnSaveLock,
    EditicsExcelBlock,
    EditicsExcelRangeOrObjectID,
    EditicsExcelRecalcIndexElement,
    EditicsExcelSheetRecalcIndex,
    EditicsPdfObjectBlock,
    EditicsPdfPageOrDocumentBlock,
    EditicsPresentationBlock,
    EditicsServerEvent,
    EditicsServerEventAdapter,
    EditicsServerEventAuth,
    EditicsServerEventAuthChanges,
    EditicsServerEventConnectState,
    EditicsServerEventCursor,
    EditicsServerEventDisconnectReason,
    EditicsServerEventDrop,
    EditicsServerEventError,
    EditicsServerEventGetLock,
    EditicsServerEventMessage,
    EditicsServerEventParsecAssignPersist,
    EditicsServerEventParsecInitialContentUploaded,
    EditicsServerEventParsecPersisted,
    EditicsServerEventReleaseLock,
    EditicsServerEventSaveChanges,
    EditicsServerEventSaveLock,
    EditicsServerEventSavePartChanges,
    EditicsServerEventUnSaveLock,
    EditicsServerEventWaitAuth,
    EditicsServerEventWarning,
)


def _snake_case(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).lower()


def _expected_test_name(cls: type) -> str:
    name = cls.__name__
    for prefix, direction in (
        ("EditicsClientEvent", "client"),
        ("EditicsServerEvent", "server"),
    ):
        if name.startswith(prefix):
            return f"test_{direction}_" + _snake_case(name.removeprefix(prefix))
    raise AssertionError(f"Unexpected protocol event class name: {name}")


def test_every_protocol_event_has_a_schema_test() -> None:
    protocol_event_classes = (
        *get_args(get_args(EditicsClientEvent)[0]),
        *get_args(get_args(EditicsServerEvent)[0]),
    )
    expected_tests = {_expected_test_name(cls) for cls in protocol_event_classes}

    schema_tests = {
        name
        for name, obj in globals().items()
        if isinstance(obj, FunctionType) and name.startswith(("test_client_", "test_server_"))
    }

    missing = expected_tests - schema_tests
    assert not missing, f"Missing schema test(s): {sorted(missing)}"
    unexpected = schema_tests - expected_tests
    assert not unexpected, (
        f"Schema test(s) without corresponding protocol event: {sorted(unexpected)}"
    )


# The editics structures relayed verbatim from/to the OnlyOffice protocol: the
# client translator copies them as-is from the OnlyOffice events into the editics
# events, and back into the OnlyOffice events on reception (see
# `client/editics/collaborative_protocol.js`), and the server stores and
# re-broadcasts them without interpretation (besides the lock recalculation).
# Those structures must strictly reject the unknown fields, since silently
# stripping a field added by a newer OnlyOffice editor version would corrupt
# the structure re-broadcast to the other participants' OnlyOffice editors
# (unlike the regular protocol events, which ignore them).
# cspell: disable
VERBATIM_OO_PROTOCOL_STRUCTURES = (
    (
        EditicsExcelRangeOrObjectID,
        '{"c1":0,"r1":1,"c2":3,"r2":5}',
    ),
    (
        EditicsExcelBlock,
        '{"guid":"excel-range-lock","sheetId":"6","type":1,"subType":null,'
        '"rangeOrObjectId":{"c1":0,"r1":1,"c2":3,"r2":5}}',
    ),
    (
        EditicsExcelBlock,
        '{"guid":"excel-object-lock","sheetId":"6","type":2,"subType":null,'
        '"rangeOrObjectId":"headerFooterEdit"}',
    ),
    (
        EditicsExcelBlock,
        '{"guid":"excel-named-range-lock","sheetId":-1,"type":1,"subType":6,"rangeOrObjectId":-1}',
    ),
    (
        EditicsExcelBlock,
        '{"guid":"excel-workbook-lock","sheetId":null,"type":3,"subType":null,'
        '"rangeOrObjectId":null}',
    ),
    (
        EditicsExcelBlock,
        '{"guid":"excel-new-named-range-lock","sheetId":-1,"type":2,"subType":null}',
    ),
    (
        EditicsPresentationBlock,
        '{"guid":"ppt-object-lock","type":1,"slideId":"slide1","objId":"1_3"}',
    ),
    (
        EditicsPresentationBlock,
        '{"guid":"ppt-slide-lock","type":2,"val":"slide1"}',
    ),
    (
        EditicsPresentationBlock,
        '{"guid":"ppt-properties-lock","type":1,"val":"core","objId":"core"}',
    ),
    (
        EditicsPdfObjectBlock,
        '{"guid":"pdf-object-lock","type":1,"pageId":"280","objId":"1_1"}',
    ),
    (
        EditicsPdfPageOrDocumentBlock,
        '{"guid":"pdf-page-lock","type":2,"objId":"282"}',
    ),
    (
        EditicsPdfPageOrDocumentBlock,
        '{"guid":"pdf-document-lock","type":3,"objId":"pdf-document-lock"}',
    ),
    (
        EditicsExcelRecalcIndexElement,
        '{"_recalcType":1,"_position":2,"_count":1,"m_bIsSaveIndex":false}',
    ),
    (
        EditicsExcelSheetRecalcIndex,
        '{"_arrElements":[{"_recalcType":1,"_position":2,"_count":1,"m_bIsSaveIndex":false}]}',
    ),
)
# cspell: enable


@pytest.mark.parametrize(
    ("cls", "raw"),
    VERBATIM_OO_PROTOCOL_STRUCTURES,
    ids=[
        f"{cls.__name__}-{index}" for index, (cls, _) in enumerate(VERBATIM_OO_PROTOCOL_STRUCTURES)
    ],
)
def test_type_from_verbatim_oo_protocol_reject_unknown_field(cls: Any, raw: str) -> None:
    adapter = TypeAdapter(cls)
    # Sanity check: the reference payload is valid
    adapter.validate_json(raw)
    # An unknown field is rejected
    corrupted = json.loads(raw)
    assert isinstance(corrupted, dict)
    corrupted["unexpected"] = True
    with pytest.raises(ValidationError):
        adapter.validate_json(json.dumps(corrupted))


def test_client_auth() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"auth","reconnect":null,"mode":"edit"}'
    expected = {"type": "auth", "reconnect": None, "mode": "edit"}
    # cspell: enable
    event = EditicsClientEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsClientEventAuth)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_client_auth_changes_ack() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"authChangesAck"}'
    expected = {"type": "authChangesAck"}
    # cspell: enable
    event = EditicsClientEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsClientEventAuthChangesAck)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_client_message() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"message","encryptedMessage":[3,"Gis8TV5vd4iZqrvM3e7/AA=="]}'
    expected = {"type": "message", "encryptedMessage": [3, "Gis8TV5vd4iZqrvM3e7/AA=="]}
    # cspell: enable
    event = EditicsClientEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsClientEventMessage)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_client_get_messages() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"getMessages"}'
    expected = {"type": "getMessages"}
    # cspell: enable
    event = EditicsClientEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsClientEventGetMessages)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_client_cursor() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"cursor","encryptedCursor":[3,"Dx4tPEtaaXiHlqW0w9Lh8A=="]}'
    expected = {"type": "cursor", "encryptedCursor": [3, "Dx4tPEtaaXiHlqW0w9Lh8A=="]}
    # cspell: enable
    event = EditicsClientEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsClientEventCursor)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_client_get_lock() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"getLock","block":["word-lock-1",{"guid":"excel-lock-1","sheetId":"6","type":1,"subType":null,"rangeOrObjectId":{"c1":0,"r1":1,"c2":3,"r2":5}},{"guid":"ppt-lock-1","type":1,"slideId":"slide1","objId":"1_3"}]}'
    expected = {
        "type": "getLock",
        "block": [
            "word-lock-1",
            {
                "guid": "excel-lock-1",
                "sheetId": "6",
                "type": 1,
                "subType": None,
                "rangeOrObjectId": {"c1": 0, "r1": 1, "c2": 3, "r2": 5},
            },
            {"guid": "ppt-lock-1", "type": 1, "slideId": "slide1", "objId": "1_3"},
        ],
    }
    # cspell: enable
    event = EditicsClientEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsClientEventGetLock)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_client_is_save_lock() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"isSaveLock","syncChangesIndex":7}'
    expected = {"type": "isSaveLock", "syncChangesIndex": 7}
    # cspell: enable
    event = EditicsClientEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsClientEventIsSaveLock)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_client_save_changes() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"saveChanges","encryptedChanges":[[3,"ixwtPk9aa3yNnqCxwtPk9Q=="],[3,"egs8XX+aGz1fepsdP1p7nQ=="]],"startSaveChanges":true,"endSaveChanges":true,"deleteIndex":null,"excelAdditionalInfoIndexCols":{"6":{"_arrElements":[{"_recalcType":1,"_position":2,"_count":1,"m_bIsSaveIndex":false}]}},"excelAdditionalInfoIndexRows":null,"encryptedCursorAdditionalInfo":[3,"Dx4tPEtaaXiHlqW0w9Lh8A=="],"releaseLocks":false}'
    expected = {
        "type": "saveChanges",
        "encryptedChanges": [[3, "ixwtPk9aa3yNnqCxwtPk9Q=="], [3, "egs8XX+aGz1fepsdP1p7nQ=="]],
        "startSaveChanges": True,
        "endSaveChanges": True,
        "deleteIndex": None,
        "excelAdditionalInfoIndexCols": {
            "6": {
                "_arrElements": [
                    {"_recalcType": 1, "_position": 2, "_count": 1, "m_bIsSaveIndex": False}
                ]
            }
        },
        "excelAdditionalInfoIndexRows": None,
        "encryptedCursorAdditionalInfo": [3, "Dx4tPEtaaXiHlqW0w9Lh8A=="],
        "releaseLocks": False,
    }
    # cspell: enable
    event = EditicsClientEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsClientEventSaveChanges)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_client_un_save_lock() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"unSaveLock"}'
    expected = {"type": "unSaveLock"}
    # cspell: enable
    event = EditicsClientEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsClientEventUnSaveLock)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_client_un_lock_document() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"unLockDocument","isSave":false,"unlock":true,"deleteIndex":null,"releaseLocks":false}'
    expected = {
        "type": "unLockDocument",
        "isSave": False,
        "unlock": True,
        "deleteIndex": None,
        "releaseLocks": False,
    }
    # cspell: enable
    event = EditicsClientEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsClientEventUnLockDocument)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_client_close() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"close"}'
    expected = {"type": "close"}
    # cspell: enable
    event = EditicsClientEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsClientEventClose)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_client_parsec_request_persist() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"parsecRequestPersist"}'
    expected = {"type": "parsecRequestPersist"}
    # cspell: enable
    event = EditicsClientEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsClientEventParsecRequestPersist)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_client_parsec_persist_outcome() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"parsecPersistOutcome","persistTime":1735689604000,"outcome":"success","details":null}'
    expected = {
        "type": "parsecPersistOutcome",
        "persistTime": 1735689604000,
        "outcome": "success",
        "details": None,
    }
    # cspell: enable
    event = EditicsClientEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsClientEventParsecPersistOutcome)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_auth() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"auth","participants":[{"indexUser":1,"deviceId":"de10a11cec0010000000000000000000","view":false},{"indexUser":2,"deviceId":"de10808c001000000000000000000000","view":true}],"participantSessionId":"e562e5fd21794d2b8e485d527d28b900","participantIndexUser":1,"participantSessionTimeConnect":1735689601000,"openedAt":1735689600000,"locks":[{"time":1735689602000,"holder":["de10a11cec0010000000000000000000",1],"block":"word-lock-1"}],"messages":[{"time":1735689602500,"author":["de10808c001000000000000000000000",2],"encryptedMessage":[3,"Gis8TV5vd4iZqrvM3e7/AA=="]}],"initialContentUploaded":true,"lastPersistedTime":1735689603000}'
    expected = {
        "type": "auth",
        "participants": [
            {"indexUser": 1, "deviceId": "de10a11cec0010000000000000000000", "view": False},
            {"indexUser": 2, "deviceId": "de10808c001000000000000000000000", "view": True},
        ],
        "participantSessionId": "e562e5fd21794d2b8e485d527d28b900",
        "participantIndexUser": 1,
        "participantSessionTimeConnect": 1735689601000,
        "openedAt": 1735689600000,
        "locks": [
            {
                "time": 1735689602000,
                "holder": ["de10a11cec0010000000000000000000", 1],
                "block": "word-lock-1",
            }
        ],
        "messages": [
            {
                "time": 1735689602500,
                "author": ["de10808c001000000000000000000000", 2],
                "encryptedMessage": [3, "Gis8TV5vd4iZqrvM3e7/AA=="],
            }
        ],
        "initialContentUploaded": True,
        "lastPersistedTime": 1735689603000,
    }
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventAuth)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_connect_state() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"connectState","participantsTimestamp":1735689605000,"participants":[{"indexUser":1,"deviceId":"de10a11cec0010000000000000000000","view":false},{"indexUser":2,"deviceId":"de10808c001000000000000000000000","view":true}],"waitAuth":false}'
    expected = {
        "type": "connectState",
        "participantsTimestamp": 1735689605000,
        "participants": [
            {"indexUser": 1, "deviceId": "de10a11cec0010000000000000000000", "view": False},
            {"indexUser": 2, "deviceId": "de10808c001000000000000000000000", "view": True},
        ],
        "waitAuth": False,
    }
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventConnectState)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_auth_changes() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"authChanges","changes":[{"index":1,"author":["de10a11cec0010000000000000000000",1],"time":1735689601000,"encryptedChange":[3,"ixwtPk9aa3yNnqCxwtPk9Q=="]},{"index":2,"author":["de10a11cec0010000000000000000000",1],"time":1735689601100,"encryptedChange":[3,"egs8XX+aGz1fepsdP1p7nQ=="]}]}'
    expected = {
        "type": "authChanges",
        "changes": [
            {
                "index": 1,
                "author": ["de10a11cec0010000000000000000000", 1],
                "time": 1735689601000,
                "encryptedChange": [3, "ixwtPk9aa3yNnqCxwtPk9Q=="],
            },
            {
                "index": 2,
                "author": ["de10a11cec0010000000000000000000", 1],
                "time": 1735689601100,
                "encryptedChange": [3, "egs8XX+aGz1fepsdP1p7nQ=="],
            },
        ],
    }
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventAuthChanges)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_wait_auth() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"waitAuth","authLockedBy":{"indexUser":1,"deviceId":"de10a11cec0010000000000000000000","view":false}}'
    expected = {
        "type": "waitAuth",
        "authLockedBy": {
            "indexUser": 1,
            "deviceId": "de10a11cec0010000000000000000000",
            "view": False,
        },
    }
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventWaitAuth)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_message() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"message","messages":[{"time":1735689602500,"author":["de10808c001000000000000000000000",2],"encryptedMessage":[3,"Gis8TV5vd4iZqrvM3e7/AA=="]}]}'
    expected = {
        "type": "message",
        "messages": [
            {
                "time": 1735689602500,
                "author": ["de10808c001000000000000000000000", 2],
                "encryptedMessage": [3, "Gis8TV5vd4iZqrvM3e7/AA=="],
            }
        ],
    }
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventMessage)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_cursor() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"cursor","time":1735689602600,"author":["de10a11cec0010000000000000000000",1],"encryptedCursor":[3,"Dx4tPEtaaXiHlqW0w9Lh8A=="]}'
    expected = {
        "type": "cursor",
        "time": 1735689602600,
        "author": ["de10a11cec0010000000000000000000", 1],
        "encryptedCursor": [3, "Dx4tPEtaaXiHlqW0w9Lh8A=="],
    }
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventCursor)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_get_lock() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"getLock","locks":{"word-lock-1":{"time":1735689602000,"holder":["de10a11cec0010000000000000000000",1],"block":"word-lock-1"}}}'
    expected = {
        "type": "getLock",
        "locks": {
            "word-lock-1": {
                "time": 1735689602000,
                "holder": ["de10a11cec0010000000000000000000", 1],
                "block": "word-lock-1",
            }
        },
    }
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventGetLock)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_release_lock() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"releaseLock","locks":[{"block":{"guid":"excel-lock-1","sheetId":"6","type":1,"subType":null,"rangeOrObjectId":{"c1":0,"r1":1,"c2":3,"r2":5}},"holder":["de10a11cec0010000000000000000000",1],"time":1735689602700,"changes":null}]}'
    expected = {
        "type": "releaseLock",
        "locks": [
            {
                "block": {
                    "guid": "excel-lock-1",
                    "sheetId": "6",
                    "type": 1,
                    "subType": None,
                    "rangeOrObjectId": {"c1": 0, "r1": 1, "c2": 3, "r2": 5},
                },
                "holder": ["de10a11cec0010000000000000000000", 1],
                "time": 1735689602700,
                "changes": None,
            }
        ],
    }
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventReleaseLock)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_save_lock() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"saveLock","lockedBySomebodyElse":false}'
    expected = {"type": "saveLock", "lockedBySomebodyElse": False}
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventSaveLock)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_save_changes() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"saveChanges","author":["de10a11cec0010000000000000000000",1],"changes":[{"time":1735689603000,"encryptedChange":[3,"ixwtPk9aa3yNnqCxwtPk9Q=="]}],"time":1735689603000,"changesIndex":3,"syncChangesIndex":4,"endSaveChanges":true,"locks":[{"block":{"guid":"excel-lock-1","sheetId":"6","type":1,"subType":null,"rangeOrObjectId":{"c1":0,"r1":1,"c2":3,"r2":5}},"holder":["de10a11cec0010000000000000000000",1],"time":1735689603000,"changes":null}],"excelAdditionalInfoIndexCols":null,"excelAdditionalInfoIndexRows":{"7":{"_arrElements":[{"_recalcType":2,"_position":0,"_count":1,"m_bIsSaveIndex":true}]}},"encryptedCursorAdditionalInfo":null}'
    expected = {
        "type": "saveChanges",
        "author": ["de10a11cec0010000000000000000000", 1],
        "changes": [{"time": 1735689603000, "encryptedChange": [3, "ixwtPk9aa3yNnqCxwtPk9Q=="]}],
        "time": 1735689603000,
        "changesIndex": 3,
        "syncChangesIndex": 4,
        "endSaveChanges": True,
        "locks": [
            {
                "block": {
                    "guid": "excel-lock-1",
                    "sheetId": "6",
                    "type": 1,
                    "subType": None,
                    "rangeOrObjectId": {"c1": 0, "r1": 1, "c2": 3, "r2": 5},
                },
                "holder": ["de10a11cec0010000000000000000000", 1],
                "time": 1735689603000,
                "changes": None,
            }
        ],
        "excelAdditionalInfoIndexCols": None,
        "excelAdditionalInfoIndexRows": {
            "7": {
                "_arrElements": [
                    {"_recalcType": 2, "_position": 0, "_count": 1, "m_bIsSaveIndex": True}
                ]
            }
        },
        "encryptedCursorAdditionalInfo": None,
    }
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventSaveChanges)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_save_part_changes() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"savePartChanges","changesIndex":2,"syncChangesIndex":4,"time":1735689603000}'
    expected = {
        "type": "savePartChanges",
        "changesIndex": 2,
        "syncChangesIndex": 4,
        "time": 1735689603000,
    }
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventSavePartChanges)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_un_save_lock() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"unSaveLock","index":4,"time":1735689603000,"syncChangesIndex":5}'
    expected = {"type": "unSaveLock", "index": 4, "time": 1735689603000, "syncChangesIndex": 5}
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventUnSaveLock)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_disconnect_reason() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"disconnectReason","code":4004,"description":"access deny"}'
    expected = {"type": "disconnectReason", "code": 4004, "description": "access deny"}
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventDisconnectReason)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_drop() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"drop","description":"Realm role has been revoked"}'
    expected = {"type": "drop", "description": "Realm role has been revoked"}
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventDrop)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_warning() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"warning","code":-200,"message":"The document is opened in view-only mode"}'
    expected = {
        "type": "warning",
        "code": -200,
        "message": "The document is opened in view-only mode",
    }
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventWarning)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_error() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"error","code":4010,"description":"Restore error. Document modified."}'
    expected = {"type": "error", "code": 4010, "description": "Restore error. Document modified."}
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventError)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_parsec_initial_content_uploaded() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"parsecInitialContentUploaded"}'
    expected = {"type": "parsecInitialContentUploaded"}
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventParsecInitialContentUploaded)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_parsec_assign_persist() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"parsecAssignPersist","persistTime":1735689605000,"lastChangeTime":1735689603000,"reason":"autoSave"}'
    expected = {
        "type": "parsecAssignPersist",
        "persistTime": 1735689605000,
        "lastChangeTime": 1735689603000,
        "reason": "autoSave",
    }
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventParsecAssignPersist)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected


def test_server_parsec_persisted() -> None:
    # Payload generated with Parsec 3.11.1-a.0+dev
    # cspell: disable
    raw = '{"type":"parsecPersisted","author":["de10a11cec0010000000000000000000",1],"persistTime":1735689605000}'
    expected = {
        "type": "parsecPersisted",
        "author": ["de10a11cec0010000000000000000000", 1],
        "persistTime": 1735689605000,
    }
    # cspell: enable
    event = EditicsServerEventAdapter.validate_json(raw)
    assert isinstance(event, EditicsServerEventParsecPersisted)
    assert event.model_dump(mode="json") == expected
    # Serialization round-trip: the event must be serialized back identically
    assert json.loads(event.model_dump_json()) == expected
