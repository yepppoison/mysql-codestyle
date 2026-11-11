// File input / output: decoding of opened files, download and clipboard.
// Nothing here stores the text anywhere.

export interface OpenedFile {
  text: string;
  name: string;
  /** true when the file was not valid UTF-8 and was read as Windows-1251 */
  fallbackEncoding: boolean;
}

/** Larger files are not read at all (a stored procedure is tens of KB; 2000 lines ~ 100 KB). */
export const MAX_FILE_BYTES = 5 * 1024 * 1024;

export class FileTooLargeError extends Error {}

export async function readSqlFile(file: File): Promise<OpenedFile> {
  if (file.size > MAX_FILE_BYTES) {
    throw new FileTooLargeError(`${file.name}: ${(file.size / 2 ** 20).toFixed(1)} МБ, допустимо до ${MAX_FILE_BYTES / 2 ** 20} МБ`);
  }
  const buf = await file.arrayBuffer();
  try {
    return { text: new TextDecoder("utf-8", { fatal: true }).decode(buf), name: file.name, fallbackEncoding: false };
  } catch {
    return { text: new TextDecoder("windows-1251").decode(buf), name: file.name, fallbackEncoding: true };
  }
}

export function downloadText(text: string, fileName: string, mime = "application/sql;charset=utf-8") {
  const blob = new Blob([text], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName;
  document.body.append(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Copy to the clipboard; false when the Clipboard API is not available (e.g. insecure context). */
export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

export function withSqlExtension(name: string): string {
  return name.toLowerCase().endsWith(".sql") ? name : name + ".sql";
}
