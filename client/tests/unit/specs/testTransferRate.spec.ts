// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { TransferRateCalculator } from '@/common/transferRate';
import { afterEach, describe, expect, it, vi } from 'vitest';

// Feeds `[timestamp, bytesLeft]` samples, with a constant number of files left
function feed(calculator: TransferRateCalculator, samples: Array<[number, number]>, filesLeft = 1): void {
  for (const [timestamp, bytesLeft] of samples) {
    calculator.update(bytesLeft, filesLeft, timestamp);
  }
}

describe('Transfer rate calculator', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it('Cannot estimate without samples', () => {
    const calculator = new TransferRateCalculator();

    expect(calculator.getEta(0)).to.equal(Infinity);
    expect(calculator.getEta(10000)).to.equal(Infinity);
  });

  it('Cannot estimate with a single sample', () => {
    const calculator = new TransferRateCalculator();

    feed(calculator, [[0, 10000]]);
    expect(calculator.getEta(10000)).to.equal(Infinity);
  });

  it('Waits for the speed to stabilize before estimating', () => {
    const calculator = new TransferRateCalculator();

    feed(calculator, [
      [0, 10000],
      [1000, 9000],
      [2000, 8000],
    ]);
    expect(calculator.getEta(2000)).to.equal(Infinity);
    expect(calculator.getEta(2999)).to.equal(Infinity);
    // 2000 bytes in 3s
    expect(calculator.getEta(3000)).to.be.closeTo(8000 / (2000 / 3), 0.001);
  });

  it('Estimates at a steady speed', () => {
    const calculator = new TransferRateCalculator();

    // 1000 B/s
    feed(calculator, [
      [0, 10000],
      [1000, 9000],
      [2000, 8000],
      [3000, 7000],
      [4000, 6000],
    ]);
    expect(calculator.getEta(4000)).to.be.closeTo(6, 0.001);
  });

  it('Lowers the speed when the transfer stalls', () => {
    const calculator = new TransferRateCalculator();

    feed(calculator, [
      [0, 10000],
      [1000, 9000],
      [2000, 8000],
      [3000, 7000],
    ]);
    expect(calculator.getEta(3000)).to.be.closeTo(7, 0.001);
    // No update for 3s, 3000 bytes in 6s
    expect(calculator.getEta(6000)).to.be.closeTo(14, 0.001);
  });

  it('Cannot estimate without any progress', () => {
    const calculator = new TransferRateCalculator();

    feed(calculator, [
      [0, 10000],
      [1000, 10000],
      [2000, 10000],
      [3000, 10000],
    ]);
    expect(calculator.getEta(3000)).to.equal(Infinity);
  });

  it('Ignores bytes added during the transfer', () => {
    const calculator = new TransferRateCalculator();

    feed(calculator, [
      [0, 10000],
      [1000, 9000],
      // New files are added to the transfer
      [2000, 15000],
      [3000, 14000],
    ]);
    // Only 2000 bytes of progress in 3s
    expect(calculator.getEta(3000)).to.be.closeTo(14000 / (2000 / 3), 0.001);
  });

  it('Only uses the samples from the last 20s', () => {
    const calculator = new TransferRateCalculator();
    const samples: Array<[number, number]> = [];
    let bytesLeft = 100000;

    // 1000 B/s for 10s
    for (let t = 0; t < 10000; t += 1000) {
      samples.push([t, bytesLeft]);
      bytesLeft -= 1000;
    }
    // Then 100 B/s for 30s
    for (let t = 10000; t <= 40000; t += 1000) {
      samples.push([t, bytesLeft]);
      bytesLeft -= 100;
    }
    feed(calculator, samples);

    // Only the slower speed is taken into account (87000 bytes left at 100 B/s), which would
    // not be the case if all samples were used (13000 bytes in 40s).
    expect(calculator.getEta(40000)).to.be.closeTo(870, 0.001);
  });

  it('Resets when the transfer is done', () => {
    const calculator = new TransferRateCalculator();

    feed(calculator, [
      [0, 10000],
      [1000, 9000],
      [2000, 8000],
      [3000, 7000],
    ]);
    expect(calculator.getEta(3000)).to.be.closeTo(7, 0.001);
    calculator.update(0, 0, 4000);
    expect(calculator.getEta(4000)).to.equal(Infinity);

    // A new transfer starts from scratch, with the stabilization delay
    feed(calculator, [
      [5000, 5000],
      [6000, 4500],
    ]);
    expect(calculator.getEta(6000)).to.equal(Infinity);
    expect(calculator.getEta(8000)).to.be.closeTo(4500 / (500 / 3), 0.001);
  });

  it('Does not reset while files are left', () => {
    const calculator = new TransferRateCalculator();

    // Remaining files are empty
    feed(calculator, [
      [0, 3000],
      [1000, 2000],
      [2000, 1000],
      [3000, 0],
    ]);
    expect(calculator.getEta(3000)).to.equal(0);
  });

  it('Clears the samples', () => {
    const calculator = new TransferRateCalculator();

    feed(calculator, [
      [0, 10000],
      [1000, 9000],
      [2000, 8000],
      [3000, 7000],
    ]);
    calculator.clear();
    expect(calculator.getEta(3000)).to.equal(Infinity);
  });

  it('Uses the current time by default', () => {
    vi.useFakeTimers();
    vi.setSystemTime(0);
    const calculator = new TransferRateCalculator();

    for (let i = 0; i < 4; i++) {
      calculator.update(10000 - i * 1000, 1);
      vi.advanceTimersByTime(1000);
    }
    // Last sample was at 3s with 7000 bytes left, it's now 4s
    expect(calculator.getEta()).to.be.closeTo(7000 / (3000 / 4), 0.001);
  });
});
