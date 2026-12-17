// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

// cspell: words: Visio, useridoriginal, CAAAADEAMQAzADcAAAAAAA

// Here we define `EditicsTranslator` which works as an interface between the
// OnlyOffice client (speaking the OnlyOffice protocol) and the Parsec client/server
// communication (speaking the Editics protocol).
//
// The Editics protocol is basically the OnlyOffice protocol plus an encryption
// layer to protect the sensitive fields (e.g. document modification).
//
// Note the file is used in the server tests in order to replay real OnlyOffice
// records (using a Python-controlled embedded V8 runtime, see
// server/tests/editics/test_records.py).
// This is also why this code is in Javascript: we don't want Python tests to
// depend on a the Typescript transpiler.

/**
 * @import {
 *   OOClientEvent,
 *   OOClientEventSaveChanges,
 *   OOLockEntry,
 *   OOParticipantEntry,
 *   OOServerEvent,
 *   OOServerEventAuth,
 *   OOServerEventAuthChanges,
 *   OOServerEventConnectState,
 *   OOServerEventCursor,
 *   OOServerEventGetLock,
 *   OOServerEventMessage,
 *   OOServerEventReleaseLock,
 *   OOServerEventSaveChanges,
 *   OOServerEventWaitAuth,
 * } from 'onlyoffice-editor'
 */

// ---------------------------------------------------------------------------
// Web API wrapper functions
// ---------------------------------------------------------------------------

// The V8 runtime provided by PyMiniRacer for the tests comes with none of the
// standard Web APIs. So we only use those APIs in the wrapper functions defined
// here (and that are going to be mocked during the tests).

const [textEncoder, textDecoder] = [new TextEncoder(), new TextDecoder()];

/**
 * UTF-8 encode a JS string into bytes (standard Web API: `TextEncoder`).
 * @param {string} s
 * @returns {Uint8Array}
 */
function bytesFromStr(s) {
  return textEncoder.encode(s);
}

/**
 * UTF-8 decode bytes into a JS string (standard Web API: `TextDecoder`).
 * @param {Uint8Array} bytes
 * @returns {string}
 */
function bytesToStr(bytes) {
  return textDecoder.decode(bytes);
}

const CRYPTO_BATCH_SIZE = 64;

// The payloads of a crypto batch travel as a single flat buffer: the i-th
// payload is `flat[offsets[i]..offsets[i+1]]` (so `offsets` has one more entry
// than the payload count). This is the shape used on the wire towards the
// parent (see `oo-rpc-(encrypt|decrypt)-batch` messages) and towards libparsec
// (see `workspace_editics_(encrypt|decrypt)_batch`), so a batch crosses the whole
// stack without ever being split or re-flattened.

/**
 * @param {Uint8Array[]} payloads
 * @returns {{flat: Uint8Array, offsets: number[]}}
 */
function flattenBuffers(payloads) {
  const offsets = [0];
  for (const payload of payloads) {
    offsets.push(offsets[offsets.length - 1] + payload.byteLength);
  }
  const flat = new Uint8Array(offsets[offsets.length - 1]);
  let pos = 0;
  for (const payload of payloads) {
    flat.set(payload, pos);
    pos += payload.byteLength;
  }
  return { flat, offsets };
}

/**
 * The counterpart of `flattenBuffers`: the views over the flat buffer.
 * @param {Uint8Array} flat
 * @param {number[]} offsets
 * @returns {Uint8Array[]}
 */
function unflattenBuffers(flat, offsets) {
  const payloads = [];
  for (let i = 0; i < offsets.length - 1; i++) {
    payloads.push(flat.subarray(offsets[i], offsets[i + 1]));
  }
  return payloads;
}

// ---------------------------------------------------------------------------
// External payload parsing
// ---------------------------------------------------------------------------

// The payloads coming from the OnlyOffice editor or from the other session
// participants (through the Parsec server) cannot be trusted to be well-formed.
// So their parsing failures are expected errors, returned as an `EditicsResult`
// with the `translation` kind (exceptions are reserved to bugs in this code).

/**
 * Parse a JSON payload coming from an external party.
 * @template T
 * @param {string} s
 * @param {string} what description of the payload, used in the error message
 * @returns {EditicsResult<T>}
 */
function parseJson(s, what) {
  try {
    return { ok: true, value: JSON.parse(s) };
  } catch (error) {
    return { ok: false, kind: 'translation', error: `Malformed ${what}: ${error}` };
  }
}

/**
 * Base64-decode a payload coming from an external party.
 * @param {string} b64
 * @param {string} what description of the payload, used in the error message
 * @returns {EditicsResult<Uint8Array>}
 */
function bytesFromBase64(b64, what) {
  try {
    return { ok: true, value: Uint8Array.fromBase64(b64) };
  } catch (error) {
    return { ok: false, kind: 'translation', error: `Malformed ${what}: ${error}` };
  }
}

/**
 * Split an editics encrypted content (coming from another session participant)
 * into its (key index, ciphertext) parts.
 * @param {EditicsEncryptedContent} encrypted
 * @param {string} what description of the payload, used in the error message
 * @returns {EditicsResult<[number, Uint8Array]>}
 */
function bytesFromEncryptedContent(encrypted, what) {
  const cipherText = bytesFromBase64(encrypted[1], what);
  return cipherText.ok ? { ok: true, value: [encrypted[0], cipherText.value] } : cipherText;
}

// ---------------------------------------------------------------------------
// EditicsTranslator
// ---------------------------------------------------------------------------

/**
 * Result of a translation.
 *
 * Any occurring error is considered as not recoverable and the integrator is
 * expected to close the editics session and inform the end user.
 * @template T
 * @typedef {{ok: true, value: T} | {ok: false, error: string, kind: 'libparsec'|'translation'}} EditicsResult<T>
 */

/**
 * Result of a server event translation (see `cookServerEvent`).
 *
 * Same as `EditicsResult`, except for the `unknown-event` kind: the editics
 * server can be more recent than this client and broadcast an event type the
 * client knows nothing about.
 * For backward compatibility reason, we don't consider this a hard error, instead
 * the integrator is expected to log it an carry on.
 * @template T
 * @typedef {{ok: true, value: T} | {ok: false, error: string, kind: 'libparsec'|'translation'|'unknown-event'}} EditicsServerResult<T>
 */

/**
 * @template T
 * @typedef {{ok: true, value: T} | {ok: false, error: string, kind: 'libparsec'}} EditicsLibparsecResult<T>
 */

/* eslint-disable max-len */
/**
 * The libparsec operations the translator depends on, provided by the integrator.
 *
 * The crypto operations are batched: a call carries all the payloads of a
 * batch at once (preserving their order, and failing as a whole), so an event
 * with many fragments doesn't cost one libparsec request per fragment. The
 * payloads travel as a single flat buffer (see `flattenBuffers`), which is
 * passed through as-is towards libparsec.
 *
 * All the payloads of a batch are sealed with the same key: `encryptBatch`
 * returns the single key index the payloads are sealed with, and
 * `decryptBatch` takes the single key index they were sealed with (this class
 * is responsible for splitting the batches when the key index changes, see
 * `_decryptInBatches`).
 * @typedef {Object} EditicsLibparsecDeps
 * @property {(deviceId: string) => Promise<EditicsLibparsecResult<string>>} getHumanLabelFromDeviceId
 * @property {(flatCleartexts: Uint8Array, offsets: number[]) => Promise<{keyIndex: number, flatCiphertexts: Uint8Array, offsets: number[]}>} encryptBatch
 * @property {(keyIndex: number, flatCiphertexts: Uint8Array, offsets: number[]) => Promise<EditicsLibparsecResult<{flatCleartexts: Uint8Array, offsets: number[]}>>} decryptBatch
 *
 * @typedef {Object} EditicsTranslatorConfig
 * @property {string} workspaceId - WorkspaceID (VlobID) hex.
 * @property {string} vlobId - VlobID hex of the document.
 * @property {boolean} isWordEditor
 */
/* eslint-enable max-len */

/**
 * One OnlyOffice spreadsheet recalc record, as carried in the `indexCols`/`indexRows`
 * keys of the OnlyOffice `excelAdditionalInfo` blob (OnlyOffice `CRecalcIndexElement`
 * wire shape: the translator moves those records around, but never inspects them).
 * @typedef {{_recalcType: 1|2, _position: number, _count: number, m_bIsSaveIndex: boolean}} OORecalcIndexElement
 */

/**
 * The OnlyOffice `indexCols`/`indexRows` shape (only sent by the spreadsheet editor):
 * sheet id -> its recalc records.
 * @typedef {Record<string, {_arrElements: Array<OORecalcIndexElement>}>} OORecalcIndex
 */

/**
 * Side-effect-free translation layer between OnlyOffice and Editics protocols.
 */
class EditicsTranslator {
  /**
   * @param {EditicsTranslatorConfig} config
   * @param {EditicsLibparsecDeps} libparsec
   */
  constructor(config, libparsec) {
    /** @type {string} */
    this.docId = `${config.workspaceId}/${config.vlobId}`;

    /** @type {EditicsTranslatorConfig} */
    this.config = config;
    /** @type {EditicsLibparsecDeps} */
    this.libparsec = libparsec;

    // The translator is stateless, except for this cache. But this is transparent
    // since the human label never changes for a given device ID.
    /** @type {Map<string, string>} */
    this._humanLabelFromDeviceIdCache = new Map();
  }

  /**
   * @param {string} deviceId
   * @returns {Promise<EditicsResult<string>>}
   */
  async getHumanLabelFromDeviceId(deviceId) {
    const found = this._humanLabelFromDeviceIdCache.get(deviceId);
    if (found !== undefined) {
      return { ok: true, value: found };
    }
    // Cache miss
    const result = await this.libparsec.getHumanLabelFromDeviceId(deviceId);
    if (result.ok) {
      // Overwrite any concurrent insertion since the result should be always the same.
      this._humanLabelFromDeviceIdCache.set(deviceId, result.value);
    }
    return result;
  }

  /**
   * Combine the results of parallel operations into a single result: the first
   * `{ok: false}` short-circuits (all the results have already been awaited,
   * since failures are not expected to be common enough to be worth cancelling).
   * @template T
   * @param {Array<EditicsResult<T>>} results
   * @returns {EditicsResult<T[]>}
   */
  _collectResults(results) {
    const values = [];
    for (const result of results) {
      if (!result.ok) {
        return result;
      }
      values.push(result.value);
    }
    return { ok: true, value: values };
  }

  /**
   * @param {EditicsParticipantIdentity} identity `(device id, index)` tuple
   * @returns {string}
   */
  _onlyofficeUserId(identity) {
    const [deviceId, indexUser] = identity;
    return `${deviceId}${indexUser}`;
  }

  // --- Session payload crypto ----------------------------------------------

  /**
   * @param {Uint8Array} cleartext
   * @returns {Promise<[number, Uint8Array]>} (key index, ciphertext)
   */
  async _encrypt(cleartext) {
    const { keyIndex, flatCiphertexts, offsets } = await this.libparsec.encryptBatch(cleartext, [0, cleartext.byteLength]);
    return [keyIndex, flatCiphertexts.subarray(offsets[0], offsets[1])];
  }

  /**
   * @param {EditicsEncryptedContent} encrypted
   * @param {string} what description of the payload, used in the error message
   * @returns {Promise<EditicsResult<Uint8Array>>}
   */
  async _decrypt(encrypted, what) {
    const parts = bytesFromEncryptedContent(encrypted, what);
    if (!parts.ok) {
      return parts;
    }
    const [keyIndex, cipherText] = parts.value;
    const result = await this.libparsec.decryptBatch(keyIndex, cipherText, [0, cipherText.byteLength]);
    if (!result.ok) {
      return result;
    }
    return { ok: true, value: result.value.flatCleartexts.subarray(result.value.offsets[0], result.value.offsets[1]) };
  }

  /**
   * Convoluted way to encrypt&cook a list of items:
   * - Encryption is done outside of our iframe (which causes communication latency),
   *   so we send the operation in batches.
   * - `prepareItem` & `cookBatch` are used to reduce memory footprint by avoiding
   *   allowing temporary data to be reclaimed by the GC early.
   * @template T
   * @param {T[]} items items to encrypt, gets altered (to free its items ASAP)
   * @param {(item: T) => EditicsResult<Uint8Array>} prepareItem convert one item into the cleartext to be encrypted
   * @param {(keyIndex: number, flat: Uint8Array, offsets: number[]) => void} cookBatch
   *   convert&collect a batch of ciphertexts into the final data
   * @returns {Promise<EditicsResult<null>>} `null` on success, the error otherwise
   */
  async _encryptInBatches(items, prepareItem, cookBatch) {
    for (let i = 0; i < items.length; i += CRYPTO_BATCH_SIZE) {
      const chunk = items.slice(i, i + CRYPTO_BATCH_SIZE);
      const cleartexts = this._collectResults(chunk.map(prepareItem));
      if (!cleartexts.ok) {
        return cleartexts;
      }
      const { flat: flatCleartexts, offsets: cleartextOffsets } = flattenBuffers(cleartexts.value);
      const { keyIndex, flatCiphertexts, offsets: ciphertextOffsets } = await this.libparsec.encryptBatch(flatCleartexts, cleartextOffsets);
      cookBatch(keyIndex, flatCiphertexts, ciphertextOffsets);
      // Allows early GC reclaim of used items (as it is likely there are referenced once)
      /** @type {unknown[]} */ (items).fill(null, i, i + chunk.length);
    }
    return { ok: true, value: null };
  }

  /**
   * Convoluted way to decrypt&cook a list of items:
   * - Decryption is done outside of our iframe (which causes communication latency),
   *   so we send the operation in batches.
   * - `prepareItem` & `cookBatch` are used to reduce memory footprint by avoiding
   *   allowing temporary data to be reclaimed by the GC early.
   * @template T
   * @param {T[]} items items to decrypt, gets altered (to free its items ASAP)
   * @param {(item: T) => EditicsResult<[number, Uint8Array]>} prepareItem convert one item into the (key index, ciphertext) to be decrypted
   * @param {(chunk: T[], cleartexts: Uint8Array[]) => void} cookBatch convert&collect a batch of cleartexts into the final data
   * @returns {Promise<EditicsResult<null>>} `null` on success, the error otherwise
   */
  async _decryptInBatches(items, prepareItem, cookBatch) {
    // Index in `items` where the current batch starts (the cooked items are
    // nulled once their batch is done, so their memory can be reclaimed early).
    let batchStart = 0;
    // Index in `items` where the current batch ends (exclusive).
    let batchEnd = 0;
    // Key index of the current batch (set with its first item).
    /** @type {number|undefined} */ let batchKeyIndex;
    /** @type {T[]} */ let batchItems = [];
    /** @type {Array<[number, Uint8Array]>} */ let batchCiphertexts = [];
    /**
     * @returns {Promise<EditicsLibparsecResult<null>>}
     */
    const flush = async () => {
      const { flat, offsets } = flattenBuffers(batchCiphertexts.map(([_keyIndex, cipherText]) => cipherText));
      const result = await this.libparsec.decryptBatch(/** @type {number} */ (batchKeyIndex), flat, offsets);
      if (!result.ok) {
        return result;
      }
      cookBatch(batchItems, unflattenBuffers(result.value.flatCleartexts, result.value.offsets));
      // Allows early GC reclaim of used items (as it is likely there are referenced once)
      /** @type {unknown[]} */ (items).fill(null, batchStart, batchEnd);
      return { ok: true, value: null };
    };
    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      const prepared = prepareItem(item);
      if (!prepared.ok) {
        return prepared;
      }
      const [itemKeyIndex, cipherText] = prepared.value;
      if (
        batchCiphertexts.length >= CRYPTO_BATCH_SIZE ||
        // Corner case: all items in the batch must use the same key index
        (batchCiphertexts.length > 0 && itemKeyIndex !== batchKeyIndex)
      ) {
        const result = await flush();
        if (!result.ok) {
          return result;
        }
        batchStart = i;
        batchItems = [];
        batchCiphertexts = [];
      }
      batchKeyIndex = itemKeyIndex;
      batchItems.push(item);
      batchCiphertexts.push([itemKeyIndex, cipherText]);
      batchEnd = i + 1;
    }
    if (batchCiphertexts.length > 0) {
      const result = await flush();
      if (!result.ok) {
        return result;
      }
    }
    return { ok: true, value: null };
  }

  // --- Client events translation -------------------------------------------

  /**
   * Convert a client event from OnlyOffice to Editics protocol.
   *
   * This is used when the OnlyOffice editor wants to communicate with the server,
   * and the returned Editics event should then be send to the Parsec server.
   *
   * Returns a `null` value if the event has no Editics counterpart (e.g. `rpc`).
   *
   * @param {OOClientEvent} oo
   * @returns {Promise<EditicsResult<EditicsClientEvent|null>>}
   */
  async cookClientEvent(oo) {
    return this._cookClientEvent(oo);
  }

  /**
   * @param {OOClientEvent} oo
   * @returns {Promise<EditicsResult<EditicsClientEvent|null>>}
   */
  async _cookClientEvent(oo) {
    switch (oo.type) {
      case 'auth': {
        /** @type {EditicsClientEventAuth} */
        const event = {
          type: 'auth',
          mode: oo.mode === 'edit' ? 'edit' : 'view',
          reconnect: null,
        };
        if (typeof oo.sessionId === 'string') {
          event.reconnect = {
            participantSessionId: oo.sessionId,
            lastOtherSaveTime: oo.lastOtherSaveTime !== -1 ? oo.lastOtherSaveTime : null,
          };
        }
        return { ok: true, value: event };
      }

      case 'close': {
        return { ok: true, value: { type: 'close' } };
      }

      case 'getMessages': {
        return {
          ok: true,
          value: {
            type: 'getMessages',
          },
        };
      }

      case 'authChangesAck': {
        return { ok: true, value: { type: 'authChangesAck' } };
      }

      case 'getLock': {
        // The OnlyOffice and editics block types are structurally compatible,
        // but the former is looser (hence the cast).
        return { ok: true, value: { type: 'getLock', block: /** @type {EditicsBlock[]} */ (oo.block) } };
      }

      case 'message': {
        const [msgKeyIndex, msgCipherText] = await this._encrypt(bytesFromStr(oo.message));
        return {
          ok: true,
          value: {
            type: 'message',
            encryptedMessage: [msgKeyIndex, msgCipherText.toBase64()],
          },
        };
      }

      case 'cursor': {
        // OnlyOffice provides the cursor as a base64-encoded payload in a
        // custom format (e.g. `"16;CAAAADEAMQAzADcAAAAAAA=="`).
        // We consider this format opaque and encrypt it as-is.
        const [keyIndex, cipherText] = await this._encrypt(bytesFromStr(oo.cursor));
        return {
          ok: true,
          value: {
            type: 'cursor',
            encryptedCursor: [keyIndex, cipherText.toBase64()],
          },
        };
      }

      case 'unLockDocument': {
        /** @type {EditicsClientEventUnLockDocument} */
        const event = {
          type: 'unLockDocument',
          isSave: oo.isSave,
          unlock: oo.unlock,
          // OnlyOffice uses `-1` as no-truncation marker, editics uses `null`.
          deleteIndex: typeof oo.deleteIndex === 'number' && oo.deleteIndex >= 0 ? oo.deleteIndex : null,
          releaseLocks: oo.releaseLocks ?? false,
        };
        // `unLockDocument` is supposed to be only send by editors, however the
        // spreadsheet editor always (i.e. also for viewers) send a all-false
        // `unLockDocument` at document load.
        //
        // Since an all-false `unLockDocument` is handled as a noop on the server,
        // we just skip it in order to simplify server's access control.
        if (!event.isSave && !event.unlock && event.deleteIndex === null && !event.releaseLocks) {
          return { ok: true, value: null };
        }
        return { ok: true, value: event };
      }

      case 'isSaveLock': {
        return { ok: true, value: { type: 'isSaveLock', syncChangesIndex: oo.syncChangesIndex } };
      }

      case 'saveChanges': {
        return await this._cookSaveChanges(oo);
      }

      case 'unSaveLock': {
        return { ok: true, value: { type: 'unSaveLock' } };
      }

      // Ignored events
      case 'clientLog': {
        return { ok: true, value: null };
      }

      case 'extendSession': {
        return { ok: true, value: null };
      }

      case 'forceSaveStart': {
        return { ok: true, value: null };
      }

      case 'openDocument': {
        return { ok: true, value: null };
      }

      case 'rpc': {
        return { ok: true, value: null };
      }

      default: {
        return {
          ok: false,
          kind: 'translation',
          error: `Unknown OnlyOffice protocol event ${JSON.stringify(oo)}`,
        };
      }
    }
  }

  /**
   * @param {OOClientEventSaveChanges} oo
   * @returns {Promise<EditicsResult<EditicsClientEventSaveChanges>>}
   */
  async _cookSaveChanges(oo) {
    // OnlyOffice editor is always configured in JSON change mode (i.e.
    // `binaryChanges: false`), so `changes` is a JSON-serialized array of
    // `<cleartext length>;<base64(cleartext)>` fragments.
    const fragments = parseJson(/** @type string */ (oo.changes), 'OnlyOffice `saveChanges.changes` payload');
    if (!fragments.ok) {
      return fragments;
    }
    if (!Array.isArray(fragments.value) || fragments.value.some((fragment) => typeof fragment !== 'string')) {
      return {
        ok: false,
        kind: 'translation',
        error: 'Malformed OnlyOffice `saveChanges.changes` payload (expected an array of strings)',
      };
    }
    // `oo.changes` is potentially a big buffer, and we no longer need it.
    // Release its likely only reference, so GC can reclaim its memory.
    /** @type {any} */ (oo).changes = null;
    /** @type {[number, string][]} */
    const encryptedChanges = [];
    const encrypted = await this._encryptInBatches(
      fragments.value,
      (fragment) => {
        // The length prefix is redundant with the base64 payload, only the
        // base64 part carries information.
        return bytesFromBase64(fragment.slice(fragment.indexOf(';') + 1), 'OnlyOffice change fragment');
      },
      (keyIndex, flatCiphertexts, offsets) => {
        for (let j = 0; j < offsets.length - 1; j++) {
          encryptedChanges.push([keyIndex, flatCiphertexts.subarray(offsets[j], offsets[j + 1]).toBase64()]);
        }
      },
    );
    if (!encrypted.ok) {
      return encrypted;
    }

    // In OnlyOffice protocol, the `excelAdditionalInfo` (despite its name) is
    // carried by all the editor types.
    // - The spreadsheet editor only sends it when there is something to carry:
    //   the `indexCols`/`indexRows` lock-shift info when columns/rows were
    //   inserted (the receivers use it to recalculate their locked ranges),
    //   and the `CursorInfo` cursor keys only when it has a document position.
    //   So a save can carry lock-shift info without any cursor part, and vice versa.
    // - The word/presentation editors always carry the cursor keys (and never the
    //   lock-shift info), with `CursorInfo` null when the editor is not in
    //   fast co-editing mode or has no document position.
    //
    // So editics protocol splits this into three fields:
    // - `excelAdditionalInfoIndex[Cols|Rows]` that contains the spreadsheet-specific infos.
    // - `encryptedCursorAdditionalInfo` that contains the cursor info use by all editors.
    /** @type {OORecalcIndex|null} */
    let excelAdditionalInfoIndexCols = null;
    /** @type {OORecalcIndex|null} */
    let excelAdditionalInfoIndexRows = null;
    /** @type {[number, string] | null} */
    let encryptedCursor = null;
    if (oo.excelAdditionalInfo !== null && oo.excelAdditionalInfo !== undefined) {
      const parsed = parseJson(oo.excelAdditionalInfo, 'OnlyOffice `saveChanges.excelAdditionalInfo` payload');
      if (!parsed.ok) {
        return parsed;
      }
      if (typeof parsed.value !== 'object' || parsed.value === null) {
        return {
          ok: false,
          kind: 'translation',
          error: 'Malformed OnlyOffice `saveChanges.excelAdditionalInfo` payload (expected a JSON object)',
        };
      }
      const additionalInfo = parsed.value;
      excelAdditionalInfoIndexCols = additionalInfo.indexCols ?? null;
      excelAdditionalInfoIndexRows = additionalInfo.indexRows ?? null;
      /** @type {Record<string, any>} */
      const cursorPart = {};
      for (const key of Object.keys(additionalInfo)) {
        if (key !== 'indexCols' && key !== 'indexRows') cursorPart[key] = additionalInfo[key];
      }
      if (Object.keys(cursorPart).length > 0) {
        const [keyIndex, cipherText] = await this._encrypt(bytesFromStr(JSON.stringify(cursorPart)));
        encryptedCursor = [keyIndex, cipherText.toBase64()];
      }
    }
    return {
      ok: true,
      value: {
        type: 'saveChanges',
        encryptedChanges,
        startSaveChanges: oo.startSaveChanges,
        endSaveChanges: oo.endSaveChanges,
        // OnlyOffice uses `-1` as no-truncation marker, editics uses `null`.
        deleteIndex: typeof oo.deleteIndex === 'number' && oo.deleteIndex >= 0 ? oo.deleteIndex : null,
        excelAdditionalInfoIndexCols,
        excelAdditionalInfoIndexRows,
        encryptedCursorAdditionalInfo: encryptedCursor,
        releaseLocks: oo.releaseLocks ?? false,
      },
    };
  }

  // --- Sever events translation --------------------------------------------

  /**
   * Convert a server event from Editics to OnlyOffice protocol.
   *
   * This is used when the server wants to communicate with the client, and the
   * returned OnlyOffice event should then be ingested by the OnlyOffice client.
   *
   * @param {EditicsServerEvent} editics
   * @returns {Promise<EditicsServerResult<OOServerEvent>>}
   */
  async cookServerEvent(editics) {
    return this._cookServerEvent(editics);
  }

  /**
   * @param {EditicsServerEvent} editics
   * @returns {Promise<EditicsServerResult<OOServerEvent>>}
   */
  async _cookServerEvent(editics) {
    switch (editics.type) {
      case 'auth': {
        return await this._cookServerAuth(editics);
      }

      case 'waitAuth': {
        return await this._cookWaitAuth(editics);
      }

      case 'connectState': {
        return this._cookConnectState(editics);
      }

      case 'message': {
        return await this._cookMessage(editics);
      }

      case 'cursor': {
        return await this._cookCursor(editics);
      }

      case 'saveLock': {
        // Reply to our `isSaveLock`: the `saveLock` field is confusingly
        // named, `false` means the save lock is granted (i.e. we may now send
        // our `saveChanges`), `true` means it is held by somebody else.
        return { ok: true, value: { type: 'saveLock', saveLock: editics.lockedBySomebodyElse } };
      }

      case 'savePartChanges': {
        return {
          ok: true,
          value: {
            type: 'savePartChanges',
            changesIndex: editics.changesIndex,
            syncChangesIndex: editics.syncChangesIndex,
          },
        };
      }

      case 'unSaveLock': {
        return {
          ok: true,
          value: {
            type: 'unSaveLock',
            // OnlyOffice uses `-1` as the "no value" sentinel for all three
            // fields (no save point established, and - for a cancellation -
            // no time/count either): the editics protocol uses `null` the
            // exact same way, so the mapping is a plain per-field conversion.
            index: editics.index ?? -1,
            time: editics.time ?? -1,
            syncChangesIndex: editics.syncChangesIndex ?? -1,
          },
        };
      }

      case 'saveChanges': {
        return await this._cookServerSaveChanges(editics);
      }

      case 'authChanges': {
        return await this._cookAuthChanges(editics);
      }

      case 'getLock': {
        return { ok: true, value: this._cookGetLock(editics) };
      }

      case 'releaseLock': {
        return { ok: true, value: this._cookReleaseLock(editics) };
      }

      case 'error': {
        // Reply to a refused session restoration (e.g. the document has been
        // modified while the participant was away, code 4010 "Restore error.
        // Document modified."): the editor reacts by closing the co-authoring
        // session.
        return {
          ok: true,
          value: {
            type: 'error',
            code: editics.code,
            description: editics.description,
          },
        };
      }

      case 'warning': {
        return { ok: true, value: { type: 'warning', code: editics.code, message: editics.message } };
      }

      case 'drop': {
        // `code` is always the DROP_CODE constant (4007) for a `drop` event,
        // OnlyOffice includes it only for symmetry with `disconnectReason`.
        return { ok: true, value: { type: 'drop', code: 4007, description: editics.description } };
      }

      case 'disconnectReason': {
        return {
          ok: true,
          value: {
            type: 'disconnectReason',
            code: editics.code,
            description: editics.description,
          },
        };
      }

      default: {
        // Not an error: the server may be more recent than this client and
        // broadcast an event it does not know about.
        return {
          ok: false,
          kind: 'unknown-event',
          error: `Unknown Editics protocol event ${JSON.stringify(editics)}`,
        };
      }
    }
  }

  /**
   * @param {EditicsServerEventAuth} editics
   * @returns {Promise<EditicsResult<OOServerEventAuth>>}
   */
  async _cookServerAuth(editics) {
    const participants = await this._onlyofficeParticipants(editics.participants);
    if (!participants.ok) {
      return participants;
    }
    /** @type {OOServerEventAuth} */
    const event = {
      type: 'auth',
      result: 1,
      participants: participants.value,
      sessionId: editics.participantSessionId,
      indexUser: editics.participantIndexUser,
      sessionTimeConnect: editics.participantSessionTimeConnect,
      openedAt: editics.openedAt,
      locks: this._onlyofficeLockTable(editics.locks),
      hasForgotten: false,
      jwt: '',
      // eslint-disable-next-line camelcase -- OnlyOffice wire field name
      g_cAscSpellCheckUrl: '',
      buildVersion: '',
      buildNumber: 0,
      licenseType: 0,
      settings: {
        reconnection: { attempts: 50, delay: 2000 },
        // It would be tempting to use the binary change mode here (faster&more
        // convenient since we are going to encrypt the changes).
        // However this flag is never used in the original OnlyOffice editor (and
        // is in fact buggy!), so we stick with the battle-tested default mode
        // where changes are encoded as a `"<length>;<base64>"` strings.
        binaryChanges: false,
        websocketMaxPayloadSize: 1572864,
        maxChangesSize: 157286400,
        // eslint-disable-next-line camelcase -- OnlyOffice wire field name
        limits_image_size: 26214400,
        // eslint-disable-next-line camelcase -- OnlyOffice wire field name
        limits_image_types_upload: 'jpg;jpeg;jpe;png;gif;bmp;svg;tiff;tif;webp;heic;heif;avif',
      },
    };
    if (editics.messages.length !== 0) {
      const messages = await this._cookMessageEntries(editics.messages);
      if (!messages.ok) {
        return messages;
      }
      event.messages = messages.value;
    }
    return { ok: true, value: event };
  }

  /**
   * @param {EditicsServerEventWaitAuth} editics
   * @returns {Promise<EditicsResult<OOServerEventWaitAuth>>}
   */
  async _cookWaitAuth(editics) {
    const humanLabel = await this.getHumanLabelFromDeviceId(editics.authLockedBy.deviceId);
    if (!humanLabel.ok) {
      return humanLabel;
    }
    return {
      ok: true,
      value: {
        type: 'waitAuth',
        lockDocument: {
          id: `${editics.authLockedBy.deviceId}${editics.authLockedBy.indexUser}`,
          idOriginal: editics.authLockedBy.deviceId,
          username: humanLabel.value,
          indexUser: editics.authLockedBy.indexUser,
          view: editics.authLockedBy.view,
          // Field never used by the editor (OnlyOffice server leaks internal data)
          connectionId: '',
          // Unused remaining fields, always false
          isCloseCoAuthoring: false,
          isLiveViewer: false,
          encrypted: false,
        },
      },
    };
  }

  /**
   * @param {EditicsServerEventConnectState} editics
   * @returns {Promise<EditicsResult<OOServerEventConnectState>>}
   */
  async _cookConnectState(editics) {
    const participants = await this._onlyofficeParticipants(editics.participants);
    if (!participants.ok) {
      return participants;
    }
    return {
      ok: true,
      value: {
        type: 'connectState',
        participantsTimestamp: editics.participantsTimestamp,
        participants: participants.value,
        waitAuth: editics.waitAuth,
      },
    };
  }

  /**
   * Decrypt each change and rebuild its OnlyOffice change entry: the OnlyOffice
   * editor is always configured in JSON change mode (i.e. `binaryChanges:
   * false`), so the `change` field is a JSON-serialized
   * `<cleartext length>;<base64(cleartext)>` fragment.
   * @param {Array<{author: EditicsParticipantIdentity, time: EditicsTimestampMs, encryptedChange: EditicsEncryptedContent}>} changes
   * @returns {Promise<EditicsResult<Array<{
   *     docid: string,
   *     change: string,
   *     time: EditicsTimestampMs,
   *     user: string,
   *     useridoriginal: string,
   *   }>>>}
   */
  async _cookChangeEntries(changes) {
    /** @type {Array<{docid: string, change: string, time: EditicsTimestampMs, user: string, useridoriginal: string}>} */
    const entries = [];
    const result = await this._decryptInBatches(
      changes,
      (chunk) => bytesFromEncryptedContent(chunk.encryptedChange, 'editics encrypted change'),
      (chunk, cleartexts) => {
        for (let j = 0; j < chunk.length; j++) {
          entries.push({
            docid: this.docId,
            change: JSON.stringify(`${cleartexts[j].byteLength};${cleartexts[j].toBase64()}`),
            time: chunk[j].time,
            user: this._onlyofficeUserId(chunk[j].author),
            useridoriginal: chunk[j].author[0],
          });
        }
      },
    );
    return result.ok ? { ok: true, value: entries } : result;
  }

  /**
   * @param {EditicsServerEventAuthChanges} editics
   * @returns {Promise<EditicsResult<OOServerEventAuthChanges>>}
   */
  async _cookAuthChanges(editics) {
    const changes = await this._cookChangeEntries(editics.changes);
    if (!changes.ok) {
      return changes;
    }
    return { ok: true, value: { type: 'authChanges', changes: changes.value } };
  }

  /**
   * @param {EditicsServerEventMessage['messages']} messages
   * @returns {Promise<EditicsResult<Array<{
   *     docid: string,
   *     message: string,
   *     time: number,
   *     user: string,
   *     useridoriginal: string,
   *     username: string,
   *   }>>>}
   */
  async _cookMessageEntries(messages) {
    /** @type {string[]} */
    const usernames = [];
    for (const m of messages) {
      const username = await this.getHumanLabelFromDeviceId(m.author[0]);
      if (!username.ok) {
        return username;
      }
      usernames.push(username.value);
    }
    /** @type {Array<{docid: string, message: string, time: number, user: string, useridoriginal: string, username: string}>} */
    const entries = [];
    // The user names have been resolved for the whole event, so `cook` keeps
    // a cursor over them (the batches are handed to `cook` in order).
    let i = 0;
    const result = await this._decryptInBatches(
      messages,
      (m) => bytesFromEncryptedContent(m.encryptedMessage, 'editics encrypted message'),
      (chunk, cleartexts) => {
        for (let j = 0; j < chunk.length; j++, i++) {
          entries.push({
            docid: this.docId,
            message: bytesToStr(cleartexts[j]),
            time: chunk[j].time,
            user: this._onlyofficeUserId(chunk[j].author),
            useridoriginal: chunk[j].author[0],
            username: usernames[i],
          });
        }
      },
    );
    return result.ok ? { ok: true, value: entries } : result;
  }

  /**
   * @param {EditicsServerEventMessage} editics
   * @returns {Promise<EditicsResult<OOServerEventMessage>>}
   */
  async _cookMessage(editics) {
    /** @type {OOServerEventMessage} */
    const event = { type: 'message' };
    if (editics.messages.length !== 0) {
      const messages = await this._cookMessageEntries(editics.messages);
      if (!messages.ok) {
        return messages;
      }
      event.messages = messages.value;
    }
    return { ok: true, value: event };
  }

  /**
   * @param {EditicsServerEventCursor} editics
   * @returns {Promise<EditicsResult<OOServerEventCursor>>}
   */
  async _cookCursor(editics) {
    const cleartext = await this._decrypt(editics.encryptedCursor, 'editics encrypted cursor');
    if (!cleartext.ok) {
      return cleartext;
    }
    return {
      ok: true,
      value: {
        type: 'cursor',
        // The editics protocol provides a single cursor movement, while the
        // OnlyOffice protocol expects a (single-element) list of messages.
        messages: [
          {
            cursor: bytesToStr(cleartext.value),
            time: editics.time,
            user: this._onlyofficeUserId(editics.author),
            useridoriginal: editics.author[0],
          },
        ],
      },
    };
  }

  /**
   * @param {EditicsServerEventGetLock} editics
   * @returns {OOServerEventGetLock}
   */
  _cookGetLock(editics) {
    /** @type {Record<string, OOLockEntry>} */
    const ooLocks = {};
    for (const key in editics.locks) {
      const lock = editics.locks[key];
      ooLocks[key] = {
        time: lock.time,
        user: this._onlyofficeUserId(lock.holder),
        block: lock.block,
      };
    }
    return { type: 'getLock', locks: ooLocks };
  }

  /**
   * @param {EditicsServerEventReleaseLock} editics
   * @returns {OOServerEventReleaseLock}
   */
  _cookReleaseLock(editics) {
    const locks = editics.locks.map((lock) => {
      return {
        block: lock.block,
        user: this._onlyofficeUserId(lock.holder),
        time: lock.time,
        changes: lock.changes,
      };
    });
    return { type: 'releaseLock', locks };
  }

  /**
   * @param {EditicsServerEventAuth['locks']} locks
   * @returns {Object<string, OOLockEntry>|Array<OOLockEntry>}
   */
  _onlyofficeLockTable(locks) {
    const records = locks.map((lock) => {
      return {
        time: lock.time,
        user: this._onlyofficeUserId(lock.holder),
        block: lock.block,
      };
    });
    // Word is the only editor that returns the locks as a record...
    if (this.config.isWordEditor) {
      /** @type {Record<string, OOLockEntry>} */
      const table = {};
      for (const record of records) {
        // In the word editor the block is the lock table key itself.
        table[/** @type {string} */ (record.block)] = record;
      }
      return table;
    } else {
      return records;
    }
  }

  /**
   * @param {EditicsServerEventSaveChanges} editics
   * @returns {Promise<EditicsResult<OOServerEventSaveChanges>>}
   */
  async _cookServerSaveChanges(editics) {
    const author = editics.author;
    // A save carries a single author for all its changes.
    const changes = await this._cookChangeEntries(editics.changes.map((c) => ({ ...c, author })));
    if (!changes.ok) {
      return changes;
    }
    const locks = editics.locks.map((lock) => {
      return {
        block: lock.block,
        user: this._onlyofficeUserId(lock.holder),
        time: lock.time,
        changes: lock.changes,
      };
    });
    /** @type {OOServerEventSaveChanges} */
    const oo = {
      type: 'saveChanges',
      changes: changes.value,
      changesIndex: editics.changesIndex,
      syncChangesIndex: editics.syncChangesIndex,
      endSaveChanges: editics.endSaveChanges,
      locks,
    };
    // Reassemble the OnlyOffice blob from its editics parts (the mirror of the
    // client -> server split): the spreadsheet lock-shift keys first (when the
    // save carries them), then the decrypted cursor keys.
    let hasExcelAdditionalInfo = false;
    let excelObj = {};
    const hasIndexCols = editics.excelAdditionalInfoIndexCols !== null;
    const hasIndexRows = editics.excelAdditionalInfoIndexRows !== null;
    if (hasIndexCols || hasIndexRows) {
      // On a structural-change save the OnlyOffice blob always carries both
      // keys (the unchanged axis as `null`), re-emit it as-is.
      excelObj.indexCols = editics.excelAdditionalInfoIndexCols;
      excelObj.indexRows = editics.excelAdditionalInfoIndexRows;
      hasExcelAdditionalInfo = true;
    }
    if (editics.encryptedCursorAdditionalInfo !== null) {
      const cleartext = await this._decrypt(editics.encryptedCursorAdditionalInfo, 'editics encrypted cursor additional info');
      if (!cleartext.ok) {
        return cleartext;
      }
      const cursorPart = parseJson(bytesToStr(cleartext.value), 'participant cursor additional info payload');
      if (!cursorPart.ok) {
        return cursorPart;
      }
      excelObj = Object.assign(excelObj, cursorPart.value);
      hasExcelAdditionalInfo = true;
    }
    if (hasExcelAdditionalInfo) {
      oo.excelAdditionalInfo = JSON.stringify(excelObj);
    }
    return { ok: true, value: oo };
  }

  // --- Participant entries helpers -------------------------------------------

  /**
   * @param {EditicsParticipantEntry[]} entries
   * @returns {Promise<EditicsResult<OOParticipantEntry[]>>}
   */
  async _onlyofficeParticipants(entries) {
    return this._collectResults(await Promise.all(entries.map((entry) => this._onlyofficeParticipantEntry(entry))));
  }

  /**
   * @param {EditicsParticipantEntry} entry
   * @returns {Promise<EditicsResult<OOParticipantEntry>>}
   */
  async _onlyofficeParticipantEntry(entry) {
    const humanLabel = await this.getHumanLabelFromDeviceId(entry.deviceId);
    if (!humanLabel.ok) {
      return humanLabel;
    }
    return {
      ok: true,
      value: {
        id: `${entry.deviceId}${entry.indexUser}`,
        idOriginal: entry.deviceId,
        username: humanLabel.value,
        indexUser: entry.indexUser,
        // Field never used by the editor (OnlyOffice server leaks internal data)
        connectionId: '',
        view: entry.view,
        // The editics protocol has no separate flag: a viewer of a live session
        // is a "live viewer" (the OnlyOffice editor uses this to know it must
        // relay the changes to the participant).
        isLiveViewer: entry.view,
        isCloseCoAuthoring: false,
        encrypted: false,
      },
    };
  }
}

export { EditicsTranslator };

// ---------------------------------------------------------------------------
// Editics protocol types
// ---------------------------------------------------------------------------

// /!\ Auto-generated code (see `misc/gen_client_editics_protocol.py`), any modification will be lost ! /!\
// The editics protocol API version spoken by this client: sent as the value of
// the `Api-Version` HTTP header on every editics request (mirror of
// `EDITICS_API_VERSION` in `server/parsec/editics_protocol.py`).
export const EDITICS_API_VERSION = '1.0';

/* eslint-disable max-len */

/**
 * @typedef {number} EditicsParticipantIndex
 *
 * @typedef {string} EditicsParticipantSessionID
 *
 * @typedef {[string, EditicsParticipantIndex]} EditicsParticipantIdentity
 *
 * @typedef {number} EditicsTimestampMs
 *
 * @typedef {string} EditicsRegionLockID
 *
 * @typedef {Object} EditicsExcelRangeOrObjectID
 * @property {number} c1
 * @property {number} r1
 * @property {number} c2
 * @property {number} r2
 *
 * @typedef {Object} EditicsExcelBlock
 * @property {EditicsRegionLockID} guid
 * @property {string|number|null} sheetId
 * @property {number} type
 * @property {number|null} subType
 * @property {EditicsExcelRangeOrObjectID|string|number|null} [rangeOrObjectId]
 *
 * @typedef {Object} EditicsPresentationObjectBlock
 * @property {EditicsRegionLockID} guid
 * @property {number} type
 * @property {string} slideId
 * @property {string} objId
 *
 * @typedef {Object} EditicsPresentationValBlock
 * @property {EditicsRegionLockID} guid
 * @property {number} type
 * @property {string} val
 *
 * @typedef {Object} EditicsPresentationValObjectBlock
 * @property {EditicsRegionLockID} guid
 * @property {number} type
 * @property {string} val
 * @property {string} objId
 *
 * @typedef {EditicsPresentationObjectBlock|EditicsPresentationValBlock|EditicsPresentationValObjectBlock} EditicsPresentationBlock
 *
 * @typedef {Object} EditicsPdfObjectBlock
 * @property {EditicsRegionLockID} guid
 * @property {number} type
 * @property {string} pageId
 * @property {string} objId
 *
 * @typedef {Object} EditicsPdfPageOrDocumentBlock
 * @property {EditicsRegionLockID} guid
 * @property {number} type
 * @property {string} objId
 *
 * @typedef {EditicsPdfObjectBlock|EditicsPdfPageOrDocumentBlock} EditicsPdfBlock
 *
 * @typedef {EditicsRegionLockID|EditicsExcelBlock|EditicsPresentationBlock|EditicsPdfBlock} EditicsBlock
 *
 * @typedef {string} EditicsBase64Ciphertext
 *
 * @typedef {number} EditicsKeyIndex
 *
 * @typedef {[EditicsKeyIndex, EditicsBase64Ciphertext]} EditicsEncryptedContent
 *
 * @typedef {Object} EditicsParticipantEntry
 * @property {EditicsParticipantIndex} indexUser
 * @property {string} deviceId
 * @property {boolean} view
 *
 * @typedef {Object} EditicsExcelRecalcIndexElement
 * @property {1|2} _recalcType
 * @property {number} _position
 * @property {number} _count
 * @property {boolean} m_bIsSaveIndex
 *
 * @typedef {Object} EditicsExcelSheetRecalcIndex
 * @property {EditicsExcelRecalcIndexElement[]} _arrElements
 *
 * @typedef {Record<string, EditicsExcelSheetRecalcIndex>} EditicsExcelRecalcIndex
 *
 * @typedef {Object} EditicsClientEventAuthReconnect
 * @property {EditicsParticipantSessionID} participantSessionId
 * @property {EditicsTimestampMs|null} lastOtherSaveTime
 *
 * @typedef {Object} EditicsClientEventAuth
 * @property {'auth'} type
 * @property {EditicsClientEventAuthReconnect|null} reconnect
 * @property {'view'|'edit'} mode
 *
 * @typedef {Object} EditicsClientEventAuthChangesAck
 * @property {'authChangesAck'} type
 *
 * @typedef {Object} EditicsClientEventGetMessages
 * @property {'getMessages'} type
 *
 * @typedef {Object} EditicsClientEventMessage
 * @property {'message'} type
 * @property {EditicsEncryptedContent} encryptedMessage
 *
 * @typedef {Object} EditicsClientEventCursor
 * @property {'cursor'} type
 * @property {EditicsEncryptedContent} encryptedCursor
 *
 * @typedef {Object} EditicsClientEventGetLock
 * @property {'getLock'} type
 * @property {EditicsBlock[]} block
 *
 * @typedef {Object} EditicsClientEventIsSaveLock
 * @property {'isSaveLock'} type
 * @property {number} syncChangesIndex
 *
 * @typedef {Object} EditicsClientEventSaveChanges
 * @property {'saveChanges'} type
 * @property {EditicsEncryptedContent[]} encryptedChanges
 * @property {boolean} startSaveChanges
 * @property {boolean} endSaveChanges
 * @property {number|null} deleteIndex
 * @property {EditicsExcelRecalcIndex|null} excelAdditionalInfoIndexCols
 * @property {EditicsExcelRecalcIndex|null} excelAdditionalInfoIndexRows
 * @property {EditicsEncryptedContent|null} encryptedCursorAdditionalInfo
 * @property {boolean} releaseLocks
 *
 * @typedef {Object} EditicsClientEventUnSaveLock
 * @property {'unSaveLock'} type
 *
 * @typedef {Object} EditicsClientEventUnLockDocument
 * @property {'unLockDocument'} type
 * @property {boolean} isSave
 * @property {boolean} unlock
 * @property {number|null} deleteIndex
 * @property {boolean} releaseLocks
 *
 * @typedef {Object} EditicsClientEventClose
 * @property {'close'} type
 *
 * @typedef {Object} EditicsClientEventParsecRequestPersist
 * @property {'parsecRequestPersist'} type
 *
 * @typedef {Object} EditicsClientEventParsecPersistOutcome
 * @property {'parsecPersistOutcome'} type
 * @property {EditicsTimestampMs} persistTime
 * @property {'success'|'notReady'} outcome
 * @property {string|null} [details]
 *
 * @typedef {EditicsClientEventAuth|EditicsClientEventAuthChangesAck|EditicsClientEventMessage|EditicsClientEventGetMessages|EditicsClientEventCursor|EditicsClientEventGetLock|EditicsClientEventIsSaveLock|EditicsClientEventSaveChanges|EditicsClientEventUnSaveLock|EditicsClientEventUnLockDocument|EditicsClientEventClose|EditicsClientEventParsecRequestPersist|EditicsClientEventParsecPersistOutcome} EditicsClientEvent
 *
 * @typedef {Object} EditicsServerEventAuth
 * @property {'auth'} type
 * @property {EditicsParticipantEntry[]} participants
 * @property {EditicsParticipantSessionID} participantSessionId
 * @property {EditicsParticipantIndex} participantIndexUser
 * @property {EditicsTimestampMs} participantSessionTimeConnect
 * @property {EditicsTimestampMs} openedAt
 * @property {Array<{time:EditicsTimestampMs, holder:EditicsParticipantIdentity, block:EditicsBlock}>} locks
 * @property {Array<{time:EditicsTimestampMs, author:EditicsParticipantIdentity, encryptedMessage:EditicsEncryptedContent}>} messages
 * @property {boolean} initialContentUploaded
 * @property {EditicsTimestampMs} lastPersistedTime
 *
 * @typedef {Object} EditicsServerEventConnectState
 * @property {'connectState'} type
 * @property {EditicsTimestampMs} participantsTimestamp
 * @property {EditicsParticipantEntry[]} participants
 * @property {boolean} waitAuth
 *
 * @typedef {Object} EditicsServerEventAuthChanges
 * @property {'authChanges'} type
 * @property {Array<{index:number, author:EditicsParticipantIdentity, time:EditicsTimestampMs, encryptedChange:EditicsEncryptedContent}>} changes
 *
 * @typedef {Object} EditicsServerEventWaitAuth
 * @property {'waitAuth'} type
 * @property {EditicsParticipantEntry} authLockedBy
 *
 * @typedef {Object} EditicsServerEventMessage
 * @property {'message'} type
 * @property {Array<{time:EditicsTimestampMs, author:EditicsParticipantIdentity, encryptedMessage:EditicsEncryptedContent}>} messages
 *
 * @typedef {Object} EditicsServerEventCursor
 * @property {'cursor'} type
 * @property {EditicsTimestampMs} time
 * @property {EditicsParticipantIdentity} author
 * @property {EditicsEncryptedContent} encryptedCursor
 *
 * @typedef {Object} EditicsServerEventGetLock
 * @property {'getLock'} type
 * @property {Record<string, {time:EditicsTimestampMs, holder:EditicsParticipantIdentity, block:EditicsBlock}>} locks
 *
 * @typedef {Object} EditicsServerEventReleaseLock
 * @property {'releaseLock'} type
 * @property {Array<{block:EditicsBlock, holder:EditicsParticipantIdentity, time:EditicsTimestampMs, changes:null}>} locks
 *
 * @typedef {Object} EditicsServerEventSaveLock
 * @property {'saveLock'} type
 * @property {boolean} lockedBySomebodyElse
 *
 * @typedef {Object} EditicsServerEventSaveChanges
 * @property {'saveChanges'} type
 * @property {EditicsParticipantIdentity} author
 * @property {Array<{time:EditicsTimestampMs, encryptedChange:EditicsEncryptedContent}>} changes
 * @property {EditicsTimestampMs} time
 * @property {number} changesIndex
 * @property {number} syncChangesIndex
 * @property {boolean} endSaveChanges
 * @property {Array<{block:EditicsBlock, holder:EditicsParticipantIdentity, time:EditicsTimestampMs, changes:null}>} locks
 * @property {EditicsExcelRecalcIndex|null} excelAdditionalInfoIndexCols
 * @property {EditicsExcelRecalcIndex|null} excelAdditionalInfoIndexRows
 * @property {EditicsEncryptedContent|null} encryptedCursorAdditionalInfo
 *
 * @typedef {Object} EditicsServerEventSavePartChanges
 * @property {'savePartChanges'} type
 * @property {number} changesIndex
 * @property {number} syncChangesIndex
 * @property {EditicsTimestampMs} time
 *
 * @typedef {Object} EditicsServerEventUnSaveLock
 * @property {'unSaveLock'} type
 * @property {number|null} index
 * @property {EditicsTimestampMs|null} time
 * @property {number|null} syncChangesIndex
 *
 * @typedef {Object} EditicsServerEventDisconnectReason
 * @property {'disconnectReason'} type
 * @property {4004} code
 * @property {string} description
 *
 * @typedef {Object} EditicsServerEventDrop
 * @property {'drop'} type
 * @property {string} description
 *
 * @typedef {Object} EditicsServerEventWarning
 * @property {'warning'} type
 * @property {number} code
 * @property {string} message
 *
 * @typedef {Object} EditicsServerEventError
 * @property {'error'} type
 * @property {number} code
 * @property {string} description
 *
 * @typedef {Object} EditicsServerEventParsecInitialContentUploaded
 * @property {'parsecInitialContentUploaded'} type
 *
 * @typedef {'autoSave'|'participantRequest'} EditicsServerEventParsecAssignPersistReason
 *
 * @typedef {Object} EditicsServerEventParsecAssignPersist
 * @property {'parsecAssignPersist'} type
 * @property {EditicsTimestampMs} persistTime
 * @property {EditicsTimestampMs} lastChangeTime
 * @property {EditicsServerEventParsecAssignPersistReason} reason
 *
 * @typedef {Object} EditicsServerEventParsecPersisted
 * @property {'parsecPersisted'} type
 * @property {EditicsParticipantIdentity} author
 * @property {EditicsTimestampMs} persistTime
 *
 * @typedef {EditicsServerEventAuth|EditicsServerEventConnectState|EditicsServerEventAuthChanges|EditicsServerEventWaitAuth|EditicsServerEventMessage|EditicsServerEventCursor|EditicsServerEventGetLock|EditicsServerEventReleaseLock|EditicsServerEventSaveLock|EditicsServerEventSaveChanges|EditicsServerEventSavePartChanges|EditicsServerEventUnSaveLock|EditicsServerEventDisconnectReason|EditicsServerEventDrop|EditicsServerEventWarning|EditicsServerEventError|EditicsServerEventParsecInitialContentUploaded|EditicsServerEventParsecAssignPersist|EditicsServerEventParsecPersisted} EditicsServerEvent
 */

/* eslint-enable max-len */
// /!\ End of auto-generated code /!\
