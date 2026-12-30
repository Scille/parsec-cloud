// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

// Test data contains partial words and misspellings on purpose
// cspell:disable

import { highlight, HighlightSegment, match, MatchResult } from '@/common/search';
import { describe, expect, it } from 'vitest';

// Surrounds the highlighted parts with brackets, `[doc]ument.txt`
function search(pattern: string, value: string): string {
  return highlight(value, match(pattern, value))
    .map((segment) => (segment.match ? `[${segment.text}]` : segment.text))
    .join('');
}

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
    // Typos are not matched
    ['docment', 'document.txt', []],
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

  describe('Basic', () => {
    it.each([
      ['doc', 'document.txt', '[doc]ument.txt'],
      ['doc', 'My Document.docx', 'My [Doc]ument.[doc]x'],
      ['DOC', 'document.txt', '[doc]ument.txt'],
      ['test', 'latest.txt', 'la[test].txt'],
      ['document.txt', 'document.txt', '[document.txt]'],
      // Spaces around the pattern are ignored
      ['  doc ', 'document.txt', '[doc]ument.txt'],
      // Characters outside of the basic multilingual plane
      ['doc', '📁 doc.txt', '📁 [doc].txt'],
      ['📁', '📁 doc.txt', '[📁] doc.txt'],
      // Works on paths
      ['doc', '/folder/doc/sub', '/folder/[doc]/sub'],
    ])('Highlights %s in %s', (pattern: string, value: string, expected: string) => {
      expect(search(pattern, value)).to.equal(expected);
    });

    it.each([
      // Close, but not the same
      ['report', 'airport.png'],
      ['contract', 'contact.txt'],
      ['facture', 'fracture.jpg'],
      ['client', 'clinet_final.docx'],
      ['20251', '20261.pdf'],
      ['documents', 'document.txt'],
      // Nothing to search
      ['', 'document.txt'],
      ['   ', 'my  document   final.txt'],
      ['doc', ''],
    ])('Does not match "%s" in "%s"', (pattern: string, value: string) => {
      expect(match(pattern, value)).to.deep.equal([]);
    });
  });

  describe('Accents', () => {
    // Decomposed characters are escaped, they would be impossible to tell apart otherwise
    it.each([
      ['resume', 'Résumé.pdf', '[Résumé].pdf'],
      ['résumé', 'resume.pdf', '[resume].pdf'],
      ['RÉSUMÉ', 'résumé.pdf', '[résumé].pdf'],
      ['resumé', 'Résume.pdf', '[Résume].pdf'],
      ['noel', 'Noël 2025.jpg', '[Noël] 2025.jpg'],
      ['francais', 'Cours de Français.docx', 'Cours de [Français].docx'],
      ['espana', 'España.png', '[España].png'],
      ['marche', 'Réunion   marché.odt', 'Réunion   [marché].odt'],
      ['istanbul', 'İstanbul.txt', '[İstanbul].txt'],
      // Decomposed name
      ['resume', 'Re\u0301sume\u0301.pdf', '[Re\u0301sume\u0301].pdf'],
      ['r\u00e9sum\u00e9', 'Re\u0301sume\u0301.pdf', '[Re\u0301sume\u0301].pdf'],
      ['sum', 'Re\u0301sume\u0301.pdf', 'Re\u0301[sum]e\u0301.pdf'],
      ['pdf', 'Re\u0301sume\u0301.pdf', 'Re\u0301sume\u0301.[pdf]'],
      // The accent is never separated from its letter
      ['re', 'Re\u0301sume\u0301.pdf', '[Re\u0301]sume\u0301.pdf'],
      // Decomposed pattern
      ['re\u0301sume\u0301', 'R\u00e9sum\u00e9.pdf', '[R\u00e9sum\u00e9].pdf'],
      // Not an accent, but is also decomposed
      ['한글', '한글.txt', '[한글].txt'],
    ])('Highlights %s in %s', (pattern: string, value: string, expected: string) => {
      expect(search(pattern, value)).to.equal(expected);
    });
  });

  describe('Replaced characters', () => {
    it.each([
      // One character in the name, two in the pattern
      ['coeur', 'Cœur.png', '[Cœur].png'],
      ['oeuvre', 'Œuvre.pdf', '[Œuvre].pdf'],
      ['aether', 'Æther.txt', '[Æther].txt'],
      ['strasse', 'Straße.pdf', '[Straße].pdf'],
      // The other way around
      ['cœur', 'Coeur.png', '[Coeur].png'],
      ['straße', 'Strasse.pdf', '[Strasse].pdf'],
      // Half a character cannot be highlighted
      ['eur', 'Cœur.png', 'C[œur].png'],
      ['co', 'Cœur.png', '[Cœ]ur.png'],
      // Found twice in the same character, highlighted once
      ['s', 'Straße.pdf', '[S]tra[ß]e.pdf'],
      // What comes after is not shifted
      ['png', 'Cœur.png', 'Cœur.[png]'],
    ])('Highlights %s in %s', (pattern: string, value: string, expected: string) => {
      expect(search(pattern, value)).to.equal(expected);
    });

    it.each([
      ['arc en ciel', 'arc-en-ciel.png', '[arc-en-ciel].png'],
      ['arc-en-ciel', 'arc en ciel.png', '[arc en ciel].png'],
      ['arc_en_ciel', 'Arc-En-Ciel.png', '[Arc-En-Ciel].png'],
      ['rapport final', 'rapport.final.docx', '[rapport.final].docx'],
      ['v1.2', 'v1 2.txt', '[v1 2].txt'],
      ['dupont jean', 'Dupont, Jean.pdf', '[Dupont, Jean].pdf'],
      ["l'été", 'Photos de l’ete.zip', 'Photos de [l’ete].zip'],
      ['l’été', "Photos de l'ete.zip", "Photos de [l'ete].zip"],
      // Consecutive separators are the same as one
      ['budget 2026', 'Budget - 2026.xlsx', '[Budget - 2026].xlsx'],
      ['budget - 2026', 'Budget_2026.xlsx', '[Budget_2026].xlsx'],
      ['final', 'a  -  b _ final.docx', 'a  -  b _ [final].docx'],
      // Separators around the pattern are ignored
      ['.docx', 'report.docx', 'report.[docx]'],
      ['_report-', 'my report.docx', 'my [report].docx'],
      // Other symbols are left alone
      ['c++', 'C++ notes.txt', '[C++] notes.txt'],
      ['a & b', 'a & b.txt', '[a & b].txt'],
    ])('Handles separators, highlights %s in %s', (pattern: string, value: string, expected: string) => {
      expect(search(pattern, value)).to.equal(expected);
    });

    it.each([
      // Separators cannot be omitted
      ['arcenciel', 'arc-en-ciel.png'],
      ['verso', 'hiver soleil.txt'],
      // Other symbols are left alone
      ['c++', 'c notes.txt'],
      // Only separators, nothing to search
      ['-', 'arc-en-ciel.png'],
      ['.', 'document.txt'],
      [' - _ ', 'a - _ b.txt'],
    ])('Does not match "%s" in "%s"', (pattern: string, value: string) => {
      expect(match(pattern, value)).to.deep.equal([]);
    });
  });

  describe('Multiple words', () => {
    it.each([
      ['budget 2026', '2026 budget.xlsx', '[2026] [budget].xlsx'],
      ['document docx', 'document_specs.docx', '[document]_specs.[docx]'],
      ['resume coeur', 'Cœur - Résumé.pdf', '[Cœur] - [Résumé].pdf'],
      ['doc folder', '/folder/doc/sub', '/[folder]/[doc]/sub'],
      // Every occurrence of every word
      ['b a', 'a-b-c-a.txt', '[a]-[b]-c-[a].txt'],
      // Overlapping words are merged
      ['document doc', 'doc my document.txt', '[doc] my [document].txt'],
      ['mentir document', 'documentir.txt', '[documentir].txt'],
      ['doc doc', 'my doc.txt', 'my [doc].txt'],
      // Only the whole phrase is highlighted if there is one
      ['arc en ciel', 'Argentine arc-en-ciel.png', 'Argentine [arc-en-ciel].png'],
      ['a b', 'a b a c b.txt', '[a b] a c b.txt'],
      ['a b', 'a b c a-b.txt', '[a b] c [a-b].txt'],
      // Otherwise words can be anywhere
      ['ciel en', 'arc-en-ciel.png', 'arc-[en]-[ciel].png'],
    ])('Highlights %s in %s', (pattern: string, value: string, expected: string) => {
      expect(search(pattern, value)).to.equal(expected);
    });

    it.each([
      // Every word has to be there
      ['budget 2027', '2026 budget.xlsx'],
      ['budget final 2026', '2026 budget.xlsx'],
    ])('Does not match "%s" in "%s"', (pattern: string, value: string) => {
      expect(match(pattern, value)).to.deep.equal([]);
    });
  });
});
