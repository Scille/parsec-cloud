// Parsec Cloud (https://parsec.cloud) Copyright (c) BUSL-1.1 2016-present Scille SAS

import { Path } from '@/parsec';
import { describe, expect, it } from 'vitest';

// Only tests the functions that do not rely on libparsec
describe('Path', () => {
  it.each([
    ['file.txt', 'file', 'txt'],
    ['FILE.TXT', 'FILE', 'TXT'],
    ['Report.Pdf', 'Report', 'Pdf'],
    ['archive.tar.gz', 'archive.tar', 'gz'],
    ['a.long.file.name.txt', 'a.long.file.name', 'txt'],
    ['file', 'file', ''],
    ['', '', ''],
    // Hidden files
    ['.config', '.config', ''],
    ['.config.cfg', '.config', 'cfg'],
    ['...config.cfg', '...config', 'cfg'],
    // Trailing dot
    ['file.', 'file', ''],
    // Spaces and special characters
    ['my file (2).docx', 'my file (2)', 'docx'],
    ['résumé.pdf', 'résumé', 'pdf'],
  ])('Splits name %s', (filename: string, nameWithoutExtension: string, extension: string) => {
    expect(Path.splitName(filename)).to.deep.equal({ nameWithoutExtension, extension });
    expect(Path.filenameWithoutExtension(filename)).to.equal(nameWithoutExtension);
    // Only `getFileExtension` normalizes the case
    expect(Path.getFileExtension(filename)).to.equal(extension.toLocaleLowerCase());
  });

  it.each([
    ['/', '/'],
    ['/a/b', '/a/b'],
    ['/a/b/', '/a/b/'],
  ])('Considers %s and %s as the same', (pathA: string, pathB: string) => {
    expect(Path.areSame(pathA, pathB)).to.be.true;
  });

  it.each([
    ['/a', '/b'],
    ['/a/b', '/a/B'],
    // Paths are not normalized
    ['/a/b', '/a/b/'],
  ])('Considers %s and %s as different', (pathA: string, pathB: string) => {
    expect(Path.areSame(pathA, pathB)).to.be.false;
  });

  it.each([
    ['/', 'file.txt', '/file.txt'],
    ['/', '/file.txt', '/file.txt'],
    ['/a', 'file.txt', '/a/file.txt'],
    ['/a/', 'file.txt', '/a/file.txt'],
    ['/a', '/file.txt', '/a/file.txt'],
    ['/a/', '/file.txt', '/a/file.txt'],
    ['/a', 'b/file.txt', '/a/b/file.txt'],
    ['/a/b', 'c/d', '/a/b/c/d'],
  ])('Quick joins %s and %s', (path1: string, path2: string, expected: string) => {
    expect(Path.quickJoin(path1, path2)).to.equal(expected);
  });

  it.each([
    ['/', '/', '/'],
    ['/file.txt', '/', 'file.txt'],
    ['/a/file.txt', '/a', 'file.txt'],
    ['/a/b/c', '/a/b', 'c'],
  ])('Quick gets the parent of %s', (path: string, parent: string, current: string) => {
    expect(Path.quickParent(path)).to.deep.equal({ parent, current });
  });

  it.each([
    ['/file.txt', ['file.txt']],
    ['/a/b/file.txt', ['a', 'b', 'file.txt']],
    ['a/b', ['a', 'b']],
  ])('Quick parses %s', (path: string, expected: Array<string>) => {
    expect(Path.quickParse(path)).to.deep.equal(expected);
  });
});
