// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { ensureHttpsProtocol, getMajorMinorVersion } from '@/services/environment';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

describe('Environment', () => {
  it.each([
    ['3.5.1', '3.5'],
    ['v3.5.1', '3.5'],
    ['3.5', '3.5'],
    ['v3.5.1-a.0+dev', '3.5'],
    ['3.5.1+dev', '3.5'],
    ['3.10.0', '3.10'],
    ['12.345.6', '12.345'],
    ['  v3.5.1  ', '3.5'],
    ['3', undefined],
    ['v3', undefined],
    ['', undefined],
    ['version 3.5.1', undefined],
    ['a.b.c', undefined],
  ])('Gets the major.minor version of %s', (version: string, expected: string | undefined) => {
    expect(getMajorMinorVersion(version)).to.equal(expected);
  });

  describe('Ensure HTTPS protocol', () => {
    const logMock = vi.fn();

    beforeEach(() => {
      logMock.mockClear();
      (window as any).nativeAPI = { log: logMock };
    });

    afterEach(() => {
      delete (window as any).nativeAPI;
    });

    it.each([
      ['https://example.com'],
      ['https://example.com:8443/path?query=1'],
      ['http://example.com'],
      ['http://127.0.0.1:6770'],
      ['parsec3://example.com'],
      ['HTTPS://example.com'],
      ['Http://example.com'],
      ['PARSEC3://example.com'],
    ])('Keeps %s', (url: string) => {
      expect(ensureHttpsProtocol(url)).to.equal(url);
      expect(logMock).not.toHaveBeenCalled();
    });

    it.each([['ftp://example.com'], ['wss://example.com/socket'], ['custom+scheme://example.com']])(
      'Keeps %s with a warning',
      (url: string) => {
        expect(ensureHttpsProtocol(url)).to.equal(url);
        expect(logMock).toHaveBeenCalledOnce();
        expect(logMock).toHaveBeenCalledWith('warn', expect.stringContaining(url));
      },
    );

    it.each([
      ['example.com', 'https://example.com'],
      ['example.com:8443/path', 'https://example.com:8443/path'],
      ['localhost:6770', 'https://localhost:6770'],
      ['127.0.0.1', 'https://127.0.0.1'],
    ])('Adds https to %s', (url: string, expected: string) => {
      expect(ensureHttpsProtocol(url)).to.equal(expected);
      expect(logMock).toHaveBeenCalledOnce();
      expect(logMock).toHaveBeenCalledWith('warn', expect.stringContaining(url));
    });
  });
});
