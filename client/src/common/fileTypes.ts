// Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS

import { EntryName, Path } from '@/parsec';
import { isEditicsEnabledForDocumentType } from '@/services/editics';
import { fileTypeFromBuffer } from 'file-type';

enum FileContentType {
  Image = 'image',
  Video = 'video',
  Audio = 'audio',
  Spreadsheet = 'spreadsheet',
  Document = 'document',
  Text = 'text',
  PdfDocument = 'pdf-document',
  Presentation = 'presentation',
  Archive = 'archive',
  Unknown = 'unknown',
}

interface DetectedFileType {
  type: FileContentType;
  extension: string;
}

const OPENABLE_FILES = {
  IMAGES: ['png', 'webp', 'jpg', 'jpeg', 'svg', 'bmp', 'gif', 'avif'],
  SPREADSHEETS: ['xlsx', 'xls', 'ods'],
  DOCUMENTS: ['docx', 'odt'],
  PDF_DOCUMENTS: ['pdf'],
  AUDIOS: ['wav', 'mp3', 'ogg', 'flac', 'aac', 'm4a', 'opus', 'oga'],
  VIDEOS: ['mp4', 'mpeg', 'webm', 'mov', 'mkv'],
  PRESENTATIONS: ['pptx', 'odp'],
  ARCHIVES: ['zip'],
  // For generic text/plain
  TEXTS: [
    'xml',
    'json',
    'js',
    'jsx',
    'mjs',
    'cjs',
    'html',
    'htm',
    'xhtml',
    'sh',
    'csv',
    'css',
    'scss',
    'less',
    'py',
    'php',
    'tex',
    'txt',
    'h',
    'hpp',
    'c',
    'cpp',
    'rs',
    'java',
    'tsx',
    'ini',
    'properties',
    'cs',
    'vb',
    'swift',
    'lua',
    'rb',
    'vbs',
    'md',
    'log',
    'rst',
    'toml',
    'po',
    'vue',
    'kt',
    'yml',
    'yaml',
    'go',
    'dart',
    'sql',
    'ps1',
    'psm1',
    'psd1',
    'pl',
    'm',
    'bat',
    'cmd',
    'graphql',
    'gql',
    'proto',
    'fs',
    'fsx',
    'hbs',
    'tf',
    'scala',
    'sbt',
    'conf',
    'cfg',
    'diff',
    'patch',
  ],
};

const DETECTABLE_FILES = {
  IMAGES: [...OPENABLE_FILES.IMAGES, 'heic', 'heif', 'raw', 'dng', 'cr2', 'nef', 'arw', 'ps', 'xcf', 'ai', 'eps', 'tiff', 'tif'],
  SPREADSHEETS: [...OPENABLE_FILES.SPREADSHEETS],
  DOCUMENTS: [...OPENABLE_FILES.DOCUMENTS, 'doc'],
  PDF_DOCUMENTS: [...OPENABLE_FILES.PDF_DOCUMENTS],
  AUDIOS: [...OPENABLE_FILES.AUDIOS, 'alac', 'aiff', 'wma', 'amr', 'mid', 'midi'],
  VIDEOS: [...OPENABLE_FILES.VIDEOS, 'avi', 'ts', 'm2ts', 'mts', 'flv', 'wmv', '3gp', 'mpg'],
  PRESENTATIONS: [...OPENABLE_FILES.PRESENTATIONS, 'ppt'],
  TEXTS: [...OPENABLE_FILES.TEXTS],
  ARCHIVES: [...OPENABLE_FILES.ARCHIVES],
};

async function getMimeTypeFromBuffer(data: Uint8Array): Promise<string | undefined> {
  try {
    const result = await fileTypeFromBuffer(data);
    if (result) {
      return result.mime;
    }
    return undefined;
  } catch (err: any) {
    window.nativeAPI.log('error', `Cannot detect mimetype: ${String(err)}`);
    return undefined;
  }
}

function detectFile(name: EntryName, matcher: any): DetectedFileType {
  const ext = Path.getFileExtension(name);

  if (matcher.IMAGES.includes(ext)) {
    return { type: FileContentType.Image, extension: ext };
  }
  if (matcher.DOCUMENTS.includes(ext)) {
    return { type: FileContentType.Document, extension: ext };
  }
  if (matcher.PDF_DOCUMENTS.includes(ext)) {
    return { type: FileContentType.PdfDocument, extension: ext };
  }
  if (matcher.SPREADSHEETS.includes(ext)) {
    return { type: FileContentType.Spreadsheet, extension: ext };
  }
  if (matcher.AUDIOS.includes(ext)) {
    return { type: FileContentType.Audio, extension: ext };
  }
  if (matcher.VIDEOS.includes(ext)) {
    return { type: FileContentType.Video, extension: ext };
  }
  if (matcher.TEXTS.includes(ext)) {
    return { type: FileContentType.Text, extension: ext };
  }
  if (matcher.PRESENTATIONS.includes(ext)) {
    return { type: FileContentType.Presentation, extension: ext };
  }
  if (matcher.ARCHIVES.includes(ext)) {
    return { type: FileContentType.Archive, extension: ext };
  }
  return { type: FileContentType.Unknown, extension: ext };
}

function detectOpenableFile(name: EntryName): DetectedFileType {
  return detectFile(name, OPENABLE_FILES);
}

function detectFileContentType(name: EntryName): DetectedFileType {
  return detectFile(name, DETECTABLE_FILES);
}

function isFileEditable(name: EntryName): boolean {
  const fileContentType = detectOpenableFile(name);

  return fileContentType.type === FileContentType.Text || isEditicsEnabledForDocumentType(fileContentType.type);
}

export {
  DetectedFileType,
  detectFileContentType,
  detectOpenableFile,
  FileContentType,
  getMimeTypeFromBuffer,
  isFileEditable,
  OPENABLE_FILES,
};
