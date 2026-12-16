// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { captureConsole, formatLogEntry, LogEntry, LogLevel, WebLogger } from '@/services/webLogger';
import { DateTime } from 'luxon';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// Those tests do not use IndexedDB: the database is never opened, so entries stay in the buffer
function getBuffer(logger: WebLogger): Array<LogEntry> {
  return (logger as any).buffer;
}

describe('Web logger', () => {
  it('Formats a log entry', () => {
    expect(formatLogEntry({ timestamp: '1988-04-07T12:00:00.000Z', level: 'warn', message: 'Something happened' })).to.equal(
      '[1988-04-07T12:00:00.000Z] [warn] Something happened',
    );
  });

  it.each([
    ['debug', [true, true, true, true]],
    ['info', [false, true, true, true]],
    ['warn', [false, false, true, true]],
    ['error', [false, false, false, true]],
    ['all', [false, false, false, false]],
  ])('Filters levels with threshold %s', (threshold: string, expected: Array<boolean>) => {
    const logger = new WebLogger('test');

    logger.setThreshold(threshold as LogLevel | 'all');
    expect((['debug', 'info', 'warn', 'error'] as Array<LogLevel>).map((level) => logger.isLevelEnabled(level))).to.deep.equal(expected);
  });

  it('Uses info as the default threshold', () => {
    const logger = new WebLogger('test');

    expect(logger.isLevelEnabled('debug')).to.be.false;
    expect(logger.isLevelEnabled('info')).to.be.true;
  });

  describe('Logging', () => {
    beforeEach(() => {
      vi.useFakeTimers();
      vi.setSystemTime(DateTime.utc(1988, 4, 7, 12, 0, 0).toJSDate());
    });

    afterEach(() => {
      vi.useRealTimers();
    });

    it('Buffers the entries until the database is opened', () => {
      const logger = new WebLogger('test');

      logger.log('info', 'First');
      logger.log('debug', 'Filtered out');
      logger.log('error', 'Second');
      // Flushing without a database keeps the entries
      vi.advanceTimersByTime(1000);
      expect(getBuffer(logger)).to.deep.equal([
        { level: 'info', timestamp: '1988-04-07T12:00:00.000Z', message: 'First' },
        { level: 'error', timestamp: '1988-04-07T12:00:00.000Z', message: 'Second' },
      ]);
    });

    it('Keeps only the most recent entries', () => {
      const logger = new WebLogger('test', 5);

      for (let i = 0; i < 8; i++) {
        logger.log('info', `Message ${i}`);
      }
      expect(getBuffer(logger).map((entry) => entry.message)).to.deep.equal([
        'Message 3',
        'Message 4',
        'Message 5',
        'Message 6',
        'Message 7',
      ]);
    });

    it('Gets no entries without a database', async () => {
      const logger = new WebLogger('test');

      logger.log('info', 'Message');
      expect(await logger.getEntries()).to.deep.equal([]);
    });
  });

  describe('Console capture', () => {
    const METHODS = ['debug', 'log', 'info', 'warn', 'error'] as const;
    const originals = new Map<string, any>();
    const consoleMocks = new Map<string, ReturnType<typeof vi.fn>>();
    let logMock: ReturnType<typeof vi.fn>;
    let threshold: LogLevel | 'all';
    let fakeLogger: WebLogger;

    beforeEach(() => {
      // Replace console methods with mocks before capturing them, so that tests do not print anything
      // and we can check that they are still called.
      for (const method of METHODS) {
        originals.set(method, console[method]);
        const mock = vi.fn();
        consoleMocks.set(method, mock);
        (console as any)[method] = mock;
      }
      threshold = 'debug';
      logMock = vi.fn();
      const realLogger = new WebLogger('test');
      fakeLogger = {
        isLevelEnabled: (level: LogLevel): boolean => {
          realLogger.setThreshold(threshold);
          return realLogger.isLevelEnabled(level);
        },
        log: logMock,
      } as unknown as WebLogger;
      captureConsole(fakeLogger);
    });

    afterEach(() => {
      for (const method of METHODS) {
        (console as any)[method] = originals.get(method);
      }
    });

    it.each([
      ['debug', 'debug'],
      ['log', 'debug'],
      ['info', 'info'],
      ['warn', 'warn'],
      ['error', 'error'],
    ])('Forwards console.%s with level %s', (method: string, level: string) => {
      (console as any)[method]('Message', 42);
      expect(consoleMocks.get(method)).toHaveBeenCalledExactlyOnceWith('Message', 42);
      expect(logMock).toHaveBeenCalledExactlyOnceWith(level, 'Message 42');
    });

    it('Respects the logger threshold', () => {
      threshold = 'warn';
      console.info('Filtered out');
      console.warn('Logged');

      expect(consoleMocks.get('info')).toHaveBeenCalledOnce();
      expect(logMock).toHaveBeenCalledExactlyOnceWith('warn', 'Logged');
    });

    it('Formats the arguments', () => {
      const circular: any = { name: 'circular' };
      circular.self = circular;
      const error = new Error('Failure');
      const noStackError = new Error('No stack');
      noStackError.stack = undefined;

      console.info({ key: 'value', list: [1, 2] }, null, undefined, true, BigInt(10), circular);
      console.info(error);
      console.info(noStackError);

      expect(logMock.mock.calls).to.deep.equal([
        ['info', '{"key":"value","list":[1,2]} null undefined true 10 [object Object]'],
        ['info', error.stack],
        ['info', 'Error: No stack'],
      ]);
    });

    it('Does not log what the logger prints', () => {
      logMock.mockImplementation(() => {
        console.error('Printed by the logger');
      });

      console.warn('Message');
      // The logger's own message is still printed, but not logged
      expect(consoleMocks.get('error')).toHaveBeenCalledExactlyOnceWith('Printed by the logger');
      expect(logMock).toHaveBeenCalledExactlyOnceWith('warn', 'Message');
      // The guard is released afterwards
      console.warn('Other message');
      expect(logMock).toHaveBeenCalledTimes(2);
    });
  });
});
