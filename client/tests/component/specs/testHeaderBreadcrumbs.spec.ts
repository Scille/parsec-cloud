// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import HeaderBreadcrumbs, { BreadcrumbNode } from '@/components/header/HeaderBreadcrumbs.vue';
import { Routes } from '@/router';
import { getDefaultProvideConfig, resetRoutesCalled } from '@tests/component/support/mocks';
import { mount } from '@vue/test-utils';
import { beforeEach, describe, expect, it } from 'vitest';

describe('Header breadcrumbs', () => {
  beforeEach(() => {
    resetRoutesCalled();
  });

  it('Display current device', () => {
    const NODES: BreadcrumbNode[] = [
      {
        title: 'First Node',
        data: {
          route: Routes.Workspaces,
          params: { param1: 1 },
          query: { openInvite: true },
        },
      },
      {
        title: 'Second Node',
        data: {
          route: Routes.Documents,
          params: { param2: 2 },
          query: { openInvite: true },
        },
      },
      {
        title: 'Third Node',
        data: {
          route: Routes.Documents,
          params: { param3: 3 },
          query: { openInvite: true },
        },
      },
    ];
    const wrapper = mount(HeaderBreadcrumbs, {
      props: {
        rootName: 'My Workspace',
        nodes: NODES,
      },
      global: {
        provide: getDefaultProvideConfig(),
      },
    });

    expect(wrapper.findAllComponents('ion-breadcrumb').length).to.equal(3);
    expect(wrapper.findAllComponents('ion-breadcrumb').at(0)?.text()).to.equal('First Node');
    expect(wrapper.findAllComponents('ion-breadcrumb').at(1)?.text()).to.equal('Second Node');
    expect(wrapper.findAllComponents('ion-breadcrumb').at(2)?.text()).to.equal('Third Node');

    wrapper.findAllComponents('ion-breadcrumb').at(1)?.trigger('click');
    expect(wrapper.emitted('change')?.length).to.equal(1);
    expect(wrapper.emitted('change')?.at(0)?.at(0)).to.deep.equal(NODES[1]);
  });
});
