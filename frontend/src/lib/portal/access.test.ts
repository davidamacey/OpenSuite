import { describe, expect, it } from 'vitest';
import { isAssetId, needsSession, safeNext, signOutLink } from './access';

describe('needsSession', () => {
  it('guards the portal and its data', () => {
    for (const path of ['/search', '/ask', '/status', '/moment/abc', '/v1/search', '/v1/ask']) {
      expect(needsSession(path), path).toBe(true);
    }
    expect(needsSession('/v1/assets/abc/thumbnail')).toBe(true);
    expect(needsSession('/v1/cameras')).toBe(true);
    expect(needsSession('/v1/cameras/abc/picture')).toBe(true);
  });

  it('leaves Home, sign-in and health open', () => {
    for (const path of ['/', '/signin', '/healthz', '/v1/apps', '/v1/session', '/searching']) {
      expect(needsSession(path), path).toBe(false);
    }
  });
});

describe('safeNext', () => {
  it('returns a path of this site', () => {
    expect(safeNext('/search?q=a%20b')).toBe('/search?q=a%20b');
  });

  it('refuses another site, however it is spelled', () => {
    for (const next of [
      'https://x.example',
      '//x.example',
      '/\\x.example',
      '/\t/x.example',
      'a',
      ''
    ]) {
      expect(safeNext(next), JSON.stringify(next)).toBe('/search');
    }
    expect(safeNext(null)).toBe('/search');
  });
});

describe('isAssetId', () => {
  it('takes a UUID and nothing that could walk the API', () => {
    expect(isAssetId('0199b2c4-7d1a-7c3e-9a4f-1b2c3d4e5f60')).toBe(true);
    for (const value of ['..', '%2e%2e', '0199b2c4', '']) expect(isAssetId(value)).toBe(false);
  });
});

describe('signOutLink', () => {
  it('is off until an address is set', () => {
    expect(signOutLink(undefined)).toBeNull();
    expect(signOutLink('')).toBeNull();
  });

  it('takes a web address and nothing else', () => {
    expect(signOutLink('https://auth.home.example.org/logout')).toBe(
      'https://auth.home.example.org/logout'
    );
    for (const value of ['javascript:alert(1)', '/logout', 'auth.home.example.org', 'ftp://x']) {
      expect(signOutLink(value), value).toBeNull();
    }
  });
});
