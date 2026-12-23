import { describe, expect, it } from 'vitest';
import { indexAge, timecode } from './format';

describe('timecode', () => {
  it('writes minutes and seconds, and hours only when there are any', () => {
    expect(timecode(0)).toBe('0:00');
    expect(timecode(754.6)).toBe('12:34');
    expect(timecode(3723)).toBe('1:02:03');
  });
});

describe('indexAge', () => {
  it('says how old the index is', () => {
    expect(indexAge(null)).toBe('Nothing has been indexed yet');
    expect(indexAge(20)).toBe('Index updated just now');
    expect(indexAge(180)).toBe('Index updated 3 minutes ago');
    expect(indexAge(7300)).toBe('Index updated 2 hours ago');
    expect(indexAge(200_000)).toBe('Index updated 2 days ago');
  });
});
