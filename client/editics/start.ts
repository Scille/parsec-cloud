// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { CollaborativeMode } from './collaborative';
import type { EditicsModeController } from './common';
import { onConvertToPdfRequest, onExportDocumentRequest, openEditor, PARENT_ORIGIN, parentWindow, postToParent, setTheme } from './common';
import { OfflineMode } from './offline';
import type { EditicsParentToHostMessage, EditicsRpcCloseSessionReply, EditicsRpcSaveReply } from './parent_host_api';

// The mode controller of the document being opened (offline or collaborative,
// set on `oo-event-open`): it carries everything mode-specific (see
// `EditicsModeController`), so the message handling below never branches on
// the mode itself.
let activeMode: EditicsModeController | undefined = undefined;

// The reply port of an `oo-rpc-*` message: it is always transferred along with
// the message (see `parent_host_api.ts`), a missing one is a bug on the sender
// (the parent) side.
function expectRpcPort(event: MessageEvent, command: string): MessagePort {
  const port = event.ports[0];
  if (!port) {
    throw new Error(`Bug: the '${command}' RPC message arrived without its reply port`);
  }
  return port;
}

function startHostPage(): void {
  window.addEventListener('message', function (event: MessageEvent) {
    // Filter messages that are not from the parent window.
    if (event.source !== parentWindow || event.origin !== PARENT_ORIGIN) {
      return;
    }
    const data = event.data as EditicsParentToHostMessage | undefined | null;
    if (!data) {
      return;
    }
    switch (data.command) {
      case 'oo-event-open': {
        const mode: EditicsModeController =
          data.options.collaborative !== undefined ? new CollaborativeMode(data.options) : new OfflineMode(data.options);
        activeMode = mode;
        openEditor(data.options, mode).catch(function (err: Error) {
          console.error('Error while opening the document', err);
          postToParent({ command: 'oo-event-error', details: String(err), kind: 'generic' });
        });
        break;
      }

      case 'oo-event-set-theme':
        // The app theme changed while the editor is open.
        setTheme(data.theme);
        break;

      case 'oo-rpc-request-save': {
        const port = expectRpcPort(event, data.command);
        const reply = (payload: EditicsRpcSaveReply): void => {
          port.postMessage(payload);
          port.close();
        };
        if (!activeMode || !window.ooDocEditor || !window.ooDocumentReady) {
          // Nothing editable was ever opened (or it failed to): nothing to save.
          reply({ success: true });
          return;
        }
        const mode = activeMode;
        mode.requestSave().then(reply, (e: unknown) => reply({ success: false, error: String(e) }));
        break;
      }

      case 'oo-rpc-convert-to-pdf':
        onConvertToPdfRequest(expectRpcPort(event, data.command));
        break;

      case 'oo-rpc-export-document':
        onExportDocumentRequest(expectRpcPort(event, data.command));
        break;

      case 'oo-rpc-close-session': {
        const port = expectRpcPort(event, data.command);
        const reply = (closed: boolean): void => {
          port.postMessage({ closed } satisfies EditicsRpcCloseSessionReply);
          port.close();
        };
        const mode = activeMode;
        if (!mode) {
          reply(true);
          return;
        }
        // Initiate the teardown right away (e.g. the collaborative session is
        // notified of the leave), then reply once the notification has been
        // sent, so the parent can tear the host page down right after.
        mode.close();
        mode.waitForClose().then(
          () => reply(true),
          (e: unknown) => {
            console.error('Session close failed', e);
            reply(false);
          },
        );
        break;
      }

      default:
        // Guard to have the compilation fail whenever a new message is added
        // to the protocol.
        data satisfies never;
        break;
    }
  });

  // When the page goes away (e.g. the user leaves the file editor), notify the
  // server so the other participants are told we left (`unLockDocument` +
  // `close`). The SSE stream is closed by the browser
  // itself, this is about releasing the locks and the participant slot.
  window.addEventListener('pagehide', () => {
    activeMode?.close();
  });

  postToParent({ command: 'oo-event-host-ready' });
}

startHostPage();
