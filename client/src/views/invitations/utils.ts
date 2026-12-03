// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { getOrganizationInfo, UserInvitation } from '@/parsec';
import { Information, InformationLevel, InformationManager, PresentationMode } from '@/services/informationManager';
import GreetUserModal from '@/views/users/GreetUserModal.vue';
import { modalController } from '@ionic/vue';

export async function startGreetUser(
  invitation: UserInvitation,
  informationManager: InformationManager,
  isLargeDisplay: boolean,
): Promise<void> {
  const orgInfoResult = await getOrganizationInfo();
  if (orgInfoResult.ok && orgInfoResult.value.userLimit) {
    if (orgInfoResult.value.userLimit <= orgInfoResult.value.users.active) {
      await informationManager.present(
        new Information({
          message: {
            key: 'UsersPage.greet.errors.orgLimitReached',
            data: {
              email: invitation.claimerEmail,
            },
          },
          level: InformationLevel.Error,
        }),
        PresentationMode.Modal,
      );
      return;
    }
  }

  const modal = await modalController.create({
    component: GreetUserModal,
    canDismiss: true,
    backdropDismiss: false,
    cssClass: 'greet-organization-modal',
    showBackdrop: true,
    handle: false,
    breakpoints: isLargeDisplay ? undefined : [1],
    expandToScroll: false,
    initialBreakpoint: isLargeDisplay ? undefined : 1,
    componentProps: {
      invitation: invitation,
      informationManager: informationManager,
    },
  });
  await modal.present();
  await modal.onWillDismiss();
  await modal.dismiss();
}
