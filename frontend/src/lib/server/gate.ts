import { createHash, timingSafeEqual } from 'node:crypto';
import { readFileSync } from 'node:fs';

const HEADER = 'x-gate-secret';
const MIN_LENGTH = 32;

/** Digests have one length, so the comparison takes the same time for any header. */
function digest(value: string): Buffer {
  return createHash('sha256').update(value).digest();
}

/**
 * The secret a sign-in gate in front adds to each request, from its file. Null when no file is
 * named. A named file that cannot be used stops the server rather than leaving it open.
 */
export function readGateSecret(file: string | undefined): Buffer | null {
  if (!file) return null;
  let secret: string;
  try {
    secret = readFileSync(file, 'utf8').trim();
  } catch {
    throw new Error('OPENSUITE_GATE_SECRET_FILE cannot be read');
  }
  if (secret.length < MIN_LENGTH) {
    throw new Error(`OPENSUITE_GATE_SECRET_FILE must hold at least ${MIN_LENGTH} characters`);
  }
  return digest(secret);
}

export function cameThroughGate(request: Request, secret: Buffer | null): boolean {
  return secret === null || timingSafeEqual(digest(request.headers.get(HEADER) ?? ''), secret);
}
