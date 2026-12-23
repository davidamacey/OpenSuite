import { describe, expect, it, vi } from 'vitest';
import { load } from './+layout.server';

const env = vi.hoisted(() => ({
  OPENSUITE_REQUIRE_SIGNIN: undefined as string | undefined,
  OPENSUITE_SIGNOUT_URL: undefined as string | undefined
}));
vi.mock('$app/env/private', () => env);

describe('what every page is told about signing in', () => {
  it('asks people to sign in unless it is turned off', () => {
    for (const [value, required] of [
      [undefined, true],
      ['true', true],
      ['False', false],
      ['false', false]
    ] as const) {
      env.OPENSUITE_REQUIRE_SIGNIN = value;
      expect(load({} as never), String(value)).toMatchObject({ signInRequired: required });
    }
  });
});
