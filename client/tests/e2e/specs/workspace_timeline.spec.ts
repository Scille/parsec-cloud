// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import {
  answerQuestion,
  checkWorkspaceContextMenu,
  createWorkspace,
  expect,
  fillInputModal,
  msTest,
  shareWorkspace,
} from '@tests/e2e/helpers';

msTest('Workspace activity', async ({ workspaces }) => {
  msTest.setTimeout(60_000);

  const WORKSPACE_NAME = 'Timeline';
  const sidebar = workspaces.locator('.sidebar').locator('#sidebar-workspaces');
  const wk = workspaces.locator('.workspaces-container').locator('.workspace-card-item', { hasText: WORKSPACE_NAME });

  await createWorkspace(workspaces, WORKSPACE_NAME);
  await shareWorkspace(workspaces, WORKSPACE_NAME, 'Boby McBobFace', 'Reader');

  // Archive
  await wk.click({ button: 'right' });
  await checkWorkspaceContextMenu(workspaces, 'owner', 'Archive this workspace');
  await answerQuestion(workspaces, true);
  await expect(workspaces).toShowToast(`The workspace ${WORKSPACE_NAME} has successfully been archived.`, 'Success');

  // Delete
  await sidebar.locator('#sidebar-archived-workspaces').click();
  await wk.click({ button: 'right' });
  await checkWorkspaceContextMenu(workspaces, 'archived', 'Delete this workspace');
  await answerQuestion(workspaces, true);
  await fillInputModal(workspaces, WORKSPACE_NAME);
  await expect(workspaces).toShowToast(`The workspace ${WORKSPACE_NAME} has successfully been moved to the bin.`, 'Success');

  // Restore
  await sidebar.locator('#sidebar-trashed-workspaces').click();
  await wk.click({ button: 'right' });
  await checkWorkspaceContextMenu(workspaces, 'deleted', 'Restore this workspace');
  await answerQuestion(workspaces, true);
  await expect(workspaces).toShowToast(`The workspace ${WORKSPACE_NAME} has successfully been restored.`, 'Success');

  // Unshare
  await sidebar.locator('#sidebar-all-workspaces').click();
  await expect(wk).toBeVisible();
  await wk.locator('.icon-share-container').click();
  const sharingModal = workspaces.locator('.workspace-sharing-modal');
  await expect(sharingModal).toBeVisible();
  await sharingModal.locator('.workspace-user-role', { hasText: 'Boby McBobFace' }).locator('.dropdown-button').click();
  await workspaces.locator('.dropdown-popover').getByRole('listitem').locator('.option-text__label', { hasText: 'Not shared' }).click();
  await expect(workspaces).toShowToast('The workspace is no longer shared with Boby McBobFace.', 'Success');
  await sharingModal.locator('.closeBtn').click();
  await expect(sharingModal).toBeHidden();

  // Check the activity
  await wk.click({ button: 'right' });
  await checkWorkspaceContextMenu(workspaces, 'owner', 'Activity');
  const activity = workspaces.locator('.workspace-activity');
  await expect(activity).toBeVisible();
  await expect(activity.locator('.workspace-activity-header__title')).toHaveText('Workspace activity');
  await expect(activity.locator('.workspace-activity-header__subtitle')).toHaveText(WORKSPACE_NAME);
  await expect(activity.locator('.workspace-activity-header__export')).toBeVisible();
  // Everything happened today, so a single group
  await expect(activity.locator('.activity-group')).toHaveCount(1);
  await expect(activity.locator('.activity-event-content__text')).toHaveText([
    `Alicey McAliceFace created the workspace ${WORKSPACE_NAME}.`,
    'Alicey McAliceFace added Boby McBobFace as Reader.',
    'Alicey McAliceFace archived the workspace.',
    /^The permanent deletion of the workspace is scheduled for .+\.$/,
    'Alicey McAliceFace restored the workspace.',
    'Alicey McAliceFace removed Boby McBobFace from the workspace.',
  ]);

  await activity.locator('.workspace-activity-header__close').click();
  await expect(activity).toBeHidden();
});
