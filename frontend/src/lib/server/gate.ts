import { createHash, timingSafeEqual } from 'node:crypto';
import { readFileSync } from 'node:fs';

const HEADER = 'x-gate-secret';
const MIN_LENGTH = 32;

/** Digests have one length, so the comparison takes the same time for any header. */
function digest(value: string): Buffer {
  return createHash('sha256').update(value).digest();
}

/**
 * The secret in the file that `variable` names, or null when it names none. A named file that
 * cannot be used stops the server rather than leaving it open.
 */
export function readSecretFile(variable: string, file: string | undefined): string | null {
  if (!file) return null;
  let secret: string;
  try {
    secret = readFileSync(file, 'utf8').trim();
  } catch {
    throw new Error(`${variable} cannot be read`);
  }
  if (secret.length < MIN_LENGTH) {
    throw new Error(`${variable} must hold at least ${MIN_LENGTH} characters`);
  }
  return secret;
}

/** The secret a sign-in gate in front adds to each request, ready to compare. */
export function readGateSecret(file: string | undefined): Buffer | null {
  const secret = readSecretFile('OPENSUITE_GATE_SECRET_FILE', file);
  return secret === null ? null : digest(secret);
}

export function cameThroughGate(request: Request, secret: Buffer | null): boolean {
  return secret === null || timingSafeEqual(digest(request.headers.get(HEADER) ?? ''), secret);
}
