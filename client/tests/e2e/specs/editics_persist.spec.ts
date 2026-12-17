// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { TestInfo } from '@playwright/test';
import {
  checkEntryContextMenu,
  expect,
  expectParagraphTexts,
  getEditorFrame,
  login,
  mockLibParsec,
  MsPage,
  msTest,
  pressInDocument,
  promoteSecondUserToContributor,
  saveDocument,
  typeInDocument,
  waitForDocumentLoaded,
} from '@tests/e2e/helpers';
import { trackPersistRequests } from '@tests/e2e/helpers/editics';

// Creates a new docx document from the workspace file creation menu (see
// `file_new.spec.ts` for the exhaustive coverage of the creation itself).
async function createNewDocx(documents: MsPage, name: string): Promise<void> {
  const entries = documents.locator('.folder-container').locator('.file-list-item');
  await expect(entries).toHaveCount(0);
  const actionBar = documents.locator('.action-bar');
  await actionBar.locator('.ms-action-bar-button:visible').nth(1).click();
  const popover = documents.locator('.new-file-popover');
  await expect(popover).toBeVisible();
  await popover.locator('ion-item').nth(0).click();
  const modal = documents.locator('.text-input-modal');
  await expect(modal).toBeVisible();
  await modal.locator('ion-input').locator('input').fill(name);
  await modal.locator('#next-button').click();
  await expect(modal).toBeHidden();
  await expect(entries).toHaveCount(1);
}

// Opens the first workspace entry with the editics (i.e. in collaborative
// mode when the server is online, see `FileEditor.vue`).
async function openFirstDocumentInEditor(page: MsPage): Promise<void> {
  const entry = page.locator('.folder-container').locator('.file-list-item').nth(0);
  await entry.click({ button: 'right' });
  await checkEntryContextMenu(page, 'file-full', 'Edit', { canEdit: true });
  await waitForDocumentLoaded(page);
}

msTest.describe(() => {
  msTest.use({
    documentsOptions: {
      empty: true,
    },
  });

  msTest('New document is not unsaved on open, and the edits are automatically persisted', async ({ documents }, _testInfo: TestInfo) => {
    msTest.setTimeout(180_000);
    await createNewDocx(documents, 'MyDoc.docx');

    const persistRequests = await trackPersistRequests(documents);
    await openFirstDocumentInEditor(documents);
    // The OnlyOffice editor's own save button follows the same persist state
    // (see `setEditorSaveButtonEnabled` in `editics/common.ts`): there is
    // nothing to persist on a freshly opened document.
    const editorSaveButton = (await getEditorFrame(documents)).locator('#id-toolbar-btn-save');
    await expect(editorSaveButton).toBeDisabled();

    // The freshly opened document has no modification: it is not considered
    // unsaved (the save indicator is hidden, or already says the document
    // is saved when the editor fires its own modified-changed event on
    // load), and no automatic save gets triggered (the only persist rounds
    // are the ones the editics server assigns in response to actual
    // changes).
    const topbar = documents.locator('.file-handler-topbar');
    await expect(topbar.locator('.save-info-unsaved')).toBeHidden();
    await documents.waitForTimeout(12_000);
    await expect(topbar.locator('.save-info-unsaved')).toBeHidden();
    expect(await persistRequests()).toBe(0);

    // Editing marks the document as unsaved (the session has changes that
    // are not persisted into the workspace file yet)...
    await typeInDocument(documents, 'Hello persist!');
    await expect(topbar.locator('.save-info-unsaved')).toBeVisible();
    await expect(topbar.locator('.save-info-text')).toHaveText('Unsaved changes');
    // ...and the editor's own save button stays enabled while the changes are
    // not persisted, even though the editor keeps flushing them to the session
    // (its default behavior would disable the button right after each flush,
    // see `setEditorSaveButtonEnabled` in `editics/common.ts`).
    await expect(editorSaveButton).toBeEnabled();
    await documents.waitForTimeout(5_000);
    await expect(editorSaveButton).toBeEnabled();

    // ...then the editics server automatically assigns a persist round (its
    // auto-save lets the changes settle for `editics_persist_min_wait`, 10s
    // by default): the assignee (this tab, the only participant) persists
    // the document into the workspace file, and the save state settles back
    // to saved on the `parsecPersisted` broadcast.
    await expect(topbar.locator('#saved-changes')).toBeVisible({ timeout: 30_000 });
    await expect(topbar.locator('.save-info-text')).toHaveText('Saved');
    // The persist round also disables the editor's own save button (everything
    // is persisted, there is nothing left to save).
    await expect(editorSaveButton).toBeDisabled();
    // A single persist round was needed, and no round gets re-triggered
    // once the save is done.
    expect(await persistRequests()).toBe(1);
    await documents.waitForTimeout(15_000);
    await expect(topbar.locator('.save-info-text')).toHaveText('Saved');
    expect(await persistRequests()).toBe(1);

    // The document has really been persisted into the workspace file:
    // leave the editor and reopen the document, the changes are still there.
    await topbar.locator('.back-button').click();
    await expect(documents).toBeDocumentPage({ timeout: 30_000 });
    await openFirstDocumentInEditor(documents);
    await expectParagraphTexts(documents, ['Hello persist!\r\n']);
  });

  msTest('The Ctrl+S shortcut in the editor requests a persist round', async ({ documents }, _testInfo: TestInfo) => {
    msTest.setTimeout(180_000);
    await createNewDocx(documents, 'CtrlSaveDoc.docx');

    const persistRequests = await trackPersistRequests(documents);
    await openFirstDocumentInEditor(documents);
    const topbar = documents.locator('.file-handler-topbar');
    await expect(topbar.locator('.save-info-unsaved')).toBeHidden();

    // The OnlyOffice editor handles the Ctrl+S shortcut natively (it calls
    // its api's `asc_Save`, which only flushes the local changes into the
    // co-authoring session by default): the host page hooks it so it also
    // asks the editics server for a persist round, like the save buttons do
    // (see `hookEditorUserSaves` in `editics/collaborative.ts`).
    await typeInDocument(documents, 'Hello Ctrl+S!');
    await expect(topbar.locator('.save-info-unsaved')).toBeVisible();
    await pressInDocument(documents, 'Control+S');

    // The shortcut's manual request bypasses the auto-save settle delay
    // (`editics_persist_min_wait`, 10s by default): a round completing within
    // that delay can only come from the shortcut's request.
    await expect(topbar.locator('#saved-changes')).toBeVisible({ timeout: 8_000 });
    await expect(topbar.locator('.save-info-text')).toHaveText('Saved');
    expect(await persistRequests()).toBe(1);

    // The document has really been persisted into the workspace file:
    // leave the editor and reopen the document, the changes are still there.
    await topbar.locator('.back-button').click();
    await expect(documents).toBeDocumentPage({ timeout: 30_000 });
    await openFirstDocumentInEditor(documents);
    await expectParagraphTexts(documents, ['Hello Ctrl+S!\r\n']);
  });

  msTest('A single tab gets the persist operation, the save state is updated on both tabs', async ({ documents }, _testInfo: TestInfo) => {
    msTest.setTimeout(180_000);
    await createNewDocx(documents, 'SharedDoc.docx');
    // Bob joins the collaborative session from a second tab: he must be a
    // Contributor to open the document in edit mode.
    await promoteSecondUserToContributor(documents);

    const alicePersistRequests = await trackPersistRequests(documents);
    await openFirstDocumentInEditor(documents);
    const aliceTopbar = documents.locator('.file-handler-topbar');
    await expect(aliceTopbar.locator('.save-info-unsaved')).toBeHidden();

    const bobTab = await documents.openNewTab();
    await login(bobTab, 'Boby McBobFace', 'bob@example.com');
    await bobTab.locator('.workspaces-container-grid').locator('.workspace-card-item').nth(0).click();
    await expect(bobTab).toBeDocumentPage();
    const bobPersistRequests = await trackPersistRequests(bobTab);
    await openFirstDocumentInEditor(bobTab);
    const bobTopbar = bobTab.locator('.file-handler-topbar');
    await expect(bobTopbar.locator('.save-info-unsaved')).toBeHidden();

    // Alice edits: both tabs see the change through the session...
    await typeInDocument(documents, 'Hello from Alice!');
    await expectParagraphTexts(documents, ['Hello from Alice!\r\n']);
    await expectParagraphTexts(bobTab, ['Hello from Alice!\r\n']);
    // ...and both tabs report the document as unsaved (the workspace file is
    // missing the session's changes, wherever they come from).
    await expect(aliceTopbar.locator('.save-info-unsaved')).toBeVisible();
    await expect(bobTopbar.locator('.save-info-unsaved')).toBeVisible();

    // The editics server assigns the persist round to a single participant
    // (Alice, the oldest editor) and the completion is broadcast to both
    // tabs: only Alice's tab performs the workspace persist, but both save
    // indicators settle back to saved.
    await expect(aliceTopbar.locator('#saved-changes')).toBeVisible({ timeout: 30_000 });
    await expect(bobTopbar.locator('#saved-changes')).toBeVisible({ timeout: 30_000 });
    expect(await alicePersistRequests()).toBe(1);
    expect(await bobPersistRequests()).toBe(0);

    // Bob edits in turn (at the end of the document, his cursor sitting at
    // its start since he joined): the next round is assigned the same way (to
    // a single tab) and completes.
    await pressInDocument(bobTab, 'Control+End');
    await typeInDocument(bobTab, ' and hello from Bob!');
    await expectParagraphTexts(documents, ['Hello from Alice! and hello from Bob!\r\n']);
    await expect(aliceTopbar.locator('#saved-changes')).toBeVisible({ timeout: 30_000 });
    await expect(bobTopbar.locator('#saved-changes')).toBeVisible({ timeout: 30_000 });
    expect(await alicePersistRequests()).toBe(2);
    expect(await bobPersistRequests()).toBe(0);
  });

  msTest(
    'A not-ready assignee does not break the session, the server re-elects another participant',
    async ({ documents }, _testInfo: TestInfo) => {
      msTest.setTimeout(180_000);
      await createNewDocx(documents, 'ReAssignDoc.docx');
      await promoteSecondUserToContributor(documents);

      const alicePersistRequests = await trackPersistRequests(documents);
      await openFirstDocumentInEditor(documents);
      const aliceTopbar = documents.locator('.file-handler-topbar');
      await expect(aliceTopbar.locator('.save-info-unsaved')).toBeHidden();

      const bobTab = await documents.openNewTab();
      await login(bobTab, 'Boby McBobFace', 'bob@example.com');
      await bobTab.locator('.workspaces-container-grid').locator('.workspace-card-item').nth(0).click();
      await expect(bobTab).toBeDocumentPage();
      const bobPersistRequests = await trackPersistRequests(bobTab);
      await openFirstDocumentInEditor(bobTab);
      const bobTopbar = bobTab.locator('.file-handler-topbar');
      await expect(bobTopbar.locator('.save-info-unsaved')).toBeHidden();

      // Alice's local persist now fails the way `workspaceEditicsPersistDocument`
      // does when the local overwrite of the workspace file times out (e.g. the
      // file is held open in write mode in the mountpoint, see the
      // `EntryIsBusy` error): she cannot persist right now, but her session
      // is otherwise fine.
      await mockLibParsec(documents, [
        {
          name: 'workspaceEditicsPersistDocument',
          result: {
            ok: false,
            error: {
              tag: 'WorkspaceEditicsPersistDocumentErrorEntryIsBusy',
              error: 'Local file overwrite took too long',
            },
          },
        },
      ]);

      // Alice edits: the auto-save assigns her the persist round (she has the
      // best affinity, being the oldest editor), her persist fails with
      // `EntryIsBusy` and her tab reports a `notReady` outcome to the
      // editics server...
      await typeInDocument(documents, 'Hello from Alice!');
      await expectParagraphTexts(documents, ['Hello from Alice!\r\n']);
      await expectParagraphTexts(bobTab, ['Hello from Alice!\r\n']);
      await expect(async () => {
        expect(await alicePersistRequests()).toBe(1);
      }).toPass({ timeout: 30_000 });

      // ...the server then re-elects another editor (Bob, given Alice's
      // failed round lowered her affinity) on its next monitor cycle: the
      // re-assigned round completes and both tabs settle back to saved.
      // Note Alice's session survives her failed round: her editor stays
      // open (no error UI), only the persistence was postponed.
      // Keep this timeout well below `editics_persist_attempt_timeout` (60s by
      // default): past it the server re-assigns any stuck round, so the test would
      // pass even if the re-election was broken.
      await expect(bobTopbar.locator('#saved-changes')).toBeVisible({ timeout: 30_000 });
      await expect(aliceTopbar.locator('#saved-changes')).toBeVisible({ timeout: 30_000 });
      expect(await alicePersistRequests()).toBe(1);
      expect(await bobPersistRequests()).toBe(1);
      await expect(documents.locator('.file-editor-error')).toBeHidden();
    },
  );

  msTest('An assignee leaving mid-persist does not block the next rounds', async ({ documents }, _testInfo: TestInfo) => {
    msTest.setTimeout(180_000);
    await createNewDocx(documents, 'DisconnectDoc.docx');
    await promoteSecondUserToContributor(documents);

    const alicePersistRequests = await trackPersistRequests(documents);
    await openFirstDocumentInEditor(documents);
    const aliceTopbar = documents.locator('.file-handler-topbar');
    await expect(aliceTopbar.locator('.save-info-unsaved')).toBeHidden();

    const bobTab = await documents.openNewTab();
    await login(bobTab, 'Boby McBobFace', 'bob@example.com');
    await bobTab.locator('.workspaces-container-grid').locator('.workspace-card-item').nth(0).click();
    await expect(bobTab).toBeDocumentPage();
    const bobPersistRequests = await trackPersistRequests(bobTab);
    await openFirstDocumentInEditor(bobTab);
    const bobTopbar = bobTab.locator('.file-handler-topbar');
    await expect(bobTopbar.locator('.save-info-unsaved')).toBeHidden();

    // Alice's local persist never completes (e.g. her connection died in
    // the middle of the operation).
    await documents.evaluate(() => {
      (window.libparsec as any).workspaceEditicsPersistDocument = (): Promise<never> => new Promise(() => {});
    });

    // Alice edits: the auto-save assigns her the persist round, which hangs...
    await typeInDocument(documents, 'Hello from Alice!');
    await expectParagraphTexts(documents, ['Hello from Alice!\r\n']);
    await expectParagraphTexts(bobTab, ['Hello from Alice!\r\n']);
    await expect(async () => {
      expect(await alicePersistRequests()).toBe(1);
    }).toPass({ timeout: 30_000 });

    // ...and she then goes away (her tab is closed): the editics server
    // notices the departure and re-elects Bob, whose round completes and
    // settles the save state on his tab.
    documents.skipTestbedRelease = true;
    await documents.close();
    // Keep this timeout well below `editics_persist_attempt_timeout` (60s by
    // default): past it the server re-assigns any stuck round, so the test would
    // pass even if the re-election was broken.
    await expect(bobTopbar.locator('#saved-changes')).toBeVisible({ timeout: 30_000 });
    expect(await bobPersistRequests()).toBe(1);

    // Bob keeps editing (at the end of the document, his cursor sitting at
    // its start since he joined): the next rounds are assigned to him and
    // complete.
    await pressInDocument(bobTab, 'Control+End');
    await typeInDocument(bobTab, ' and hello from Bob!');
    await expectParagraphTexts(bobTab, ['Hello from Alice! and hello from Bob!\r\n']);
    await expect(bobTopbar.locator('#saved-changes')).toBeVisible({ timeout: 30_000 });
    expect(await bobPersistRequests()).toBe(2);
  });

  msTest('Clicking the OnlyOffice save button triggers the persist round', async ({ documents }, _testInfo: TestInfo) => {
    msTest.setTimeout(180_000);
    await createNewDocx(documents, 'SaveButtonDoc.docx');

    const persistRequests = await trackPersistRequests(documents);
    await openFirstDocumentInEditor(documents);
    const topbar = documents.locator('.file-handler-topbar');
    const editorFrame = await getEditorFrame(documents);
    // The OnlyOffice editor's save button (the header quick access one, the
    // toolbar's own being hidden with `compactHeader: false`) is driven by
    // the persist state (see `setEditorSaveButtonEnabled` in
    // `editics/common.ts`): disabled on a freshly opened document with
    // nothing to persist.
    const saveButton = editorFrame.locator('#box-document-title').locator('#slot-btn-dt-save').locator('button');
    await expect(saveButton).toBeDisabled();

    // Editing enables it...
    await typeInDocument(documents, 'Hello save button!');
    await expect(saveButton).toBeEnabled();

    // ...and clicking it asks the editics server for a persist round right
    // away: the round is assigned to this tab well before the server's
    // auto-save would have kicked in (`editics_persist_min_wait`, 10s by
    // default after the last change), so the document is persisted into the
    // workspace file and both the topbar indicator and the save button
    // settle back to saved.
    await saveDocument(editorFrame);
    await expect(async () => {
      expect(await persistRequests()).toBe(1);
    }).toPass({ timeout: 8_000 });
    await expect(topbar.locator('#saved-changes')).toBeVisible({ timeout: 30_000 });
    await expect(saveButton).toBeDisabled();

    // Ditto on the next round of edits.
    await typeInDocument(documents, ' Again!');
    await expect(saveButton).toBeEnabled();
    await saveDocument(editorFrame);
    await expect(async () => {
      expect(await persistRequests()).toBe(2);
    }).toPass({ timeout: 8_000 });
    await expect(topbar.locator('#saved-changes')).toBeVisible({ timeout: 30_000 });
    await expect(saveButton).toBeDisabled();
  });
});
