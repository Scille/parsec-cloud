// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

// Test data contains partial words and misspellings on purpose
// cspell:disable

import { HighlightSegment, MatchResult, SearchInternals } from '@/parsec/search';
import { describe, expect, it } from 'vitest';

const { match, highlight } = SearchInternals;

describe('Search', () => {
  it.each([
    ['doc', 'document.txt', [{ index: 0, length: 3 }]],
    // Matches every occurrence, ignoring the case
    [
      'doc',
      'My Document.docx',
      [
        { index: 3, length: 3 },
        { index: 12, length: 3 },
      ],
    ],
    [
      'a',
      'banana.txt',
      [
        { index: 1, length: 1 },
        { index: 3, length: 1 },
        { index: 5, length: 1 },
      ],
    ],
    ['txt', 'notes.txt', [{ index: 6, length: 3 }]],
    [
      'doc',
      '/folder/doc/sub/document.txt',
      [
        { index: 8, length: 3 },
        { index: 16, length: 3 },
      ],
    ],
    // Indexes are not shifted by consecutive spaces or non-ascii characters
    ['doc', 'a  doc.txt', [{ index: 3, length: 3 }]],
    [
      'é',
      'résumé.pdf',
      [
        { index: 1, length: 1 },
        { index: 5, length: 1 },
      ],
    ],
    // Patterns of 5 characters or more allow for typos
    ['docment', 'document.txt', [{ index: 1, length: 7 }]],
    // Shorter patterns do not
    ['dcmt', 'document.txt', []],
    ['zzz', 'document.txt', []],
    // Matches on the raw name, not on an HTML representation of it
    ['lt', 'x < y.txt', []],
    ['amp', 'a & b.txt', []],
    ['<b>', 'a <b> c.txt', [{ index: 2, length: 3 }]],
  ])('Matches %s in %s', (pattern: string, value: string, expected: Array<MatchResult>) => {
    expect(match(pattern, value)).to.deep.equal(expected);
  });

  it.each([
    ['document.txt', [], [{ text: 'document.txt', match: false }]],
    [
      'document.txt',
      [{ index: 0, length: 3 }],
      [
        { text: 'doc', match: true },
        { text: 'ument.txt', match: false },
      ],
    ],
    [
      'notes.txt',
      [{ index: 6, length: 3 }],
      [
        { text: 'notes.', match: false },
        { text: 'txt', match: true },
      ],
    ],
    ['doc', [{ index: 0, length: 3 }], [{ text: 'doc', match: true }]],
    [
      'banana',
      [
        { index: 1, length: 1 },
        { index: 3, length: 1 },
      ],
      [
        { text: 'b', match: false },
        { text: 'a', match: true },
        { text: 'n', match: false },
        { text: 'a', match: true },
        { text: 'na', match: false },
      ],
    ],
    // Adjacent matches
    [
      'aab',
      [
        { index: 0, length: 1 },
        { index: 1, length: 1 },
      ],
      [
        { text: 'a', match: true },
        { text: 'a', match: true },
        { text: 'b', match: false },
      ],
    ],
    ['', [], []],
  ])('Highlights %s', (value: string, matches: Array<MatchResult>, expected: Array<HighlightSegment>) => {
    expect(highlight(value, matches)).to.deep.equal(expected);
  });

  it.each([
    ['q', '<img src=x onerror=alert(1)>q.txt'],
    ['q', '<span class="q <img src=x onerror=alert(1)>">.txt'],
    ['class', '<span class="z">y.txt'],
    ['lt', 'x &lt; y.txt'],
    ['script', '<script>alert(1)</script>'],
  ])('Keeps %s in %s as is', (pattern: string, value: string) => {
    const segments = highlight(value, match(pattern, value));

    expect(segments.some((segment) => segment.match)).to.be.true;
    // Nothing is removed or escaped, the name is rendered as text
    expect(segments.map((segment) => segment.text).join('')).to.equal(value);
  });
});
