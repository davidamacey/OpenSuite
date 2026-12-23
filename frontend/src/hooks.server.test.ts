import { randomBytes } from 'node:crypto';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const env = vi.hoisted(() => ({
  OPENSUITE_API_URL: 'http://api.invalid',
  OPENSUITE_REQUIRE_SIGNIN: 'false',
  OPENSUITE_GATE_SECRET_FILE: undefined as string | undefined,
  OPENSUITE_WEB_API_TOKEN_FILE: undefined as string | undefined
}));
vi.mock('$app/env/private', () => env);

const SECRET = randomBytes(32).toString('base64url');
const folder = mkdtempSync(join(tmpdir(), 'gate-'));
afterAll(() => rmSync(folder, { recursive: true }));

function secretFile(text: string, name = 'secret'): string {
  const path = join(folder, name);
  writeFileSync(path, text);
  return path;
}

/** The hooks as a server started with the current `env` has them. */
async function start() {
  vi.resetModules();
  const hooks = await import('./hooks.server');
  await hooks.init?.();
  return hooks;
}

async function get(path: string, headers: Record<string, string> = {}) {
  const { handle } = await start();
  const url = new URL(path, 'http://suite.home.example.org');
  const resolve = vi.fn(async () => new Response('page'));
  const event = { url, request: new Request(url, { headers }), cookies: { get: () => undefined } };
  const answer = await handle({ event, resolve } as unknown as Parameters<typeof handle>[0]);
  return { status: answer.status, served: resolve.mock.calls.length > 0 };
}

describe('the gate secret', () => {
  beforeEach(() => {
    env.OPENSUITE_GATE_SECRET_FILE = secretFile(`${SECRET}\n`);
  });

  it('refuses a request that did not come through the gate', async () => {
    for (const headers of [{}, { 'x-gate-secret': '' }, { 'x-gate-secret': `${SECRET}x` }]) {
      for (const path of ['/', '/search?q=a', '/v1/apps', '/v1/ask', '/healthz/x']) {
        expect(await get(path, headers as Record<string, string>), path).toEqual({
          status: 403,
          served: false
        });
      }
    }
  });

  it('serves a request that carries it', async () => {
    expect(await get('/v1/apps', { 'X-Gate-Secret': SECRET })).toEqual({
      status: 200,
      served: true
    });
  });

  it('leaves the health check open', async () => {
    expect(await get('/healthz')).toEqual({ status: 200, served: true });
  });

  it('is not asked for when no file is set', async () => {
    env.OPENSUITE_GATE_SECRET_FILE = undefined;
    expect(await get('/search')).toEqual({ status: 200, served: true });
  });

  it('stops the start when the file is missing or too short', async () => {
    for (const path of [join(folder, 'absent'), secretFile('short\n')]) {
      env.OPENSUITE_GATE_SECRET_FILE = path;
      await expect(start()).rejects.toThrow('OPENSUITE_GATE_SECRET_FILE');
    }
  });
});

describe('the token of the web server', () => {
  const token = randomBytes(32).toString('hex');

  beforeEach(() => {
    env.OPENSUITE_GATE_SECRET_FILE = undefined;
  });

  afterEach(() => {
    env.OPENSUITE_WEB_API_TOKEN_FILE = undefined;
    vi.unstubAllGlobals();
  });

  async function sentToApi(): Promise<(string | null)[]> {
    const fetch = vi.fn<typeof globalThis.fetch>(async () => new Response('{}'));
    vi.stubGlobal('fetch', fetch);
    await start();
    const api = await import('#lib/server/api.ts');
    const visitor = new Request('http://suite.home.example.org/', {
      headers: { 'x-web-token': 'from-the-visitor' }
    });
    await api.requestApps(visitor);
    await api.callApi({ request: visitor, cookies: { get: () => 'session' } } as never, '/v1/x');
    return fetch.mock.calls.map(([, init]) => new Headers(init?.headers).get('x-web-token'));
  }

  it('goes with every call to the API', async () => {
    env.OPENSUITE_WEB_API_TOKEN_FILE = secretFile(`${token}\n`, 'token');
    expect(await sentToApi()).toEqual([token, token]);
  });

  it('is not sent when no file is set, and a visitor cannot send one through', async () => {
    expect(await sentToApi()).toEqual([null, null]);
  });

  it('stops the start when the file cannot be used', async () => {
    env.OPENSUITE_WEB_API_TOKEN_FILE = join(folder, 'absent');
    await expect(start()).rejects.toThrow('OPENSUITE_WEB_API_TOKEN_FILE');
  });
});
