import { describe, expect, it } from 'vitest';
import { appendMoments, momentHref } from './results';
import type { Moment } from './types';

const moment = (key: string) => ({ key, start_s: 12.5, asset: { id: 'abc' } }) as Moment;

describe('results', () => {
  it('appends the next page without showing a moment twice', () => {
    const shown = appendMoments([moment('a'), moment('b')], [moment('b'), moment('c')]);
    expect(shown.map((m) => m.key)).toEqual(['a', 'b', 'c']);
  });

  it('links a moment to its second', () => {
    expect(momentHref(moment('a'))).toBe('/moment/abc?t=12.5');
  });
});
