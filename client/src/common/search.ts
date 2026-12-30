// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

// Part of a searched string, `match` indicating if it should be highlighted.
// Names are user inputs: segments are rendered as text (never as HTML) so that
// they cannot inject anything in the page.
export interface HighlightSegment {
  text: string;
  match: boolean;
}

export interface MatchResult {
  index: number;
  length: number;
}

// Match strings made only of ASCII characters
const ASCII_ONLY = /^\p{ASCII}*$/u;
// Match the specific unicode category for marks
const MARKS = /\p{M}/gu;
// Characters considered the same as a space, several in a row count as one
const SEPARATORS = /[\s\-_.,'’]+/g;
// Either a group of separators, or a character, with all the marks (accents, ...) that follow
const CHARACTERS = /(?:[\s\-_.,'’]\p{M}*)+|\P{M}\p{M}*|\p{M}+/gu;

// Removes the case and the accents, and replaces the characters that can be written in different ways.
// The result can have a different length.
function normalize(text: string): string {
  // Most names are ASCII only, no need to look for accents
  if (ASCII_ONLY.test(text)) {
    return text.toLowerCase().replace(SEPARATORS, ' ');
  }
  // NFD separates the accents from their letters ('é' becomes 'e' + '\u0301')
  // and then we strip the mark, leaving us with only the "simple" form of the letter.
  return text
    .normalize('NFD')
    .replace(MARKS, '')
    .toLowerCase()
    .replace(/œ/g, 'oe')
    .replace(/æ/g, 'ae')
    .replace(/ß/g, 'ss')
    .replace(SEPARATORS, ' ');
}

// Takes the original value, and returns an array indexed by position in the normalized value:
// `originals[i]` is where the normalized character `i` comes from in the original value.
//
// For example with 'Re\u0301s' ('Rés' with a separated accent), normalized as 'res':
//   'R'       (index 0, length 1) -> 'r', originals[0] = { index: 0, length: 1 }
//   'e\u0301' (index 1, length 2) -> 'e', originals[1] = { index: 1, length: 2 }
//   's'       (index 3, length 1) -> 's', originals[2] = { index: 3, length: 1 }
//
// Searching 'es' finds it at position 1 in 'res'. It starts with originals[1] and ends with originals[2],
// so in the original value it goes from 1 to 4 (3 + 1), accent included.
function getOriginalCharacters(value: string): Array<MatchResult> {
  const originals: Array<MatchResult> = [];

  for (const result of value.matchAll(CHARACTERS)) {
    const character = result[0];
    const original = { index: result.index, length: character.length };
    // Added once per normalized character: usually one, but '한' for example is normalized as three
    for (let i = 0; i < normalize(character).length; i++) {
      originals.push(original);
    }
  }
  return originals;
}

// Sorts the matches, and merges the ones that overlap: searching 'document doc' finds 'doc' twice
// in 'document', and searching 's' finds it twice in 'ß'.
function mergeMatches(matches: Array<MatchResult>): Array<MatchResult> {
  const merged: Array<MatchResult> = [];

  for (const current of matches.sort((a, b) => a.index - b.index)) {
    const previous = merged.at(-1);

    if (previous && current.index < previous.index + previous.length) {
      previous.length = Math.max(previous.length, current.index + current.length - previous.index);
    } else {
      merged.push(current);
    }
  }
  return merged;
}

// Finds every occurrence of the pattern, ignoring the case, the accents and the kind of separators.
// If the whole pattern cannot be found, finds its words instead: they can be in any order, but all have to be there.
// The results are positions in the original value.
export function match(pattern: string, value: string): Array<MatchResult> {
  const phrase = normalize(pattern).trim();

  if (!phrase) {
    return [];
  }
  const text = normalize(value);
  const searched = text.includes(phrase) ? [phrase] : phrase.split(' ');

  if (!searched.every((word) => text.includes(word))) {
    return [];
  }
  // Slower than the search itself, so only done for values that do match
  const originals = getOriginalCharacters(value);
  const matches: Array<MatchResult> = [];

  for (const word of searched) {
    let index = text.indexOf(word);

    while (index !== -1) {
      const first = originals[index];
      const last = originals[index + word.length - 1];
      matches.push({ index: first.index, length: last.index + last.length - first.index });
      index = text.indexOf(word, index + word.length);
    }
  }
  return mergeMatches(matches);
}

export function highlight(value: string, matches: Array<MatchResult>): Array<HighlightSegment> {
  const segments: Array<HighlightSegment> = [];
  let lastIndex = 0;

  for (const matchResult of matches) {
    if (matchResult.index > lastIndex) {
      segments.push({ text: value.slice(lastIndex, matchResult.index), match: false });
    }
    segments.push({ text: value.slice(matchResult.index, matchResult.index + matchResult.length), match: true });
    lastIndex = matchResult.index + matchResult.length;
  }
  if (lastIndex < value.length) {
    segments.push({ text: value.slice(lastIndex), match: false });
  }
  return segments;
}
