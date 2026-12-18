// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { expect, msTest, resizePage, revokeUser } from '@tests/e2e/helpers';

msTest('User activity', async ({ usersPage }) => {
  await revokeUser(usersPage, 'Boby McBobFace', 'bob@example.com');

  await resizePage(usersPage, 1600);
  await usersPage.locator('#activate-users-ms-action-bar').locator('.ms-action-bar-button', { hasText: 'Activity' }).click();

  const activity = usersPage.locator('.user-activity');
  await expect(activity).toBeVisible();
  await expect(activity.locator('.user-activity-header__title')).toHaveText('User activity');
  await expect(activity.locator('.user-activity-header__export')).toBeVisible();
  await expect(activity.locator('.activity-event-content__text')).toHaveText([
    'Alicey McAliceFace joined the organization.',
    'Alicey McAliceFace invited Boby McBobFace in the organization.',
    'Alicey McAliceFace invited Malloryy McMalloryFace in the organization.',
    'Alicey McAliceFace revoked Boby McBobFace from the organization.',
  ]);
  await expect(activity.locator('.activity-group').last().locator('.activity-event')).toHaveCount(1);

  await activity.locator('.user-activity-header__close').click();
  await expect(activity).toBeHidden();
});
