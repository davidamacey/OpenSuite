import { describe, expect, it } from 'vitest';
import { markedSegments } from './marks';

describe('markedSegments', () => {
  it('splits a snippet at the marked ranges', () => {
    expect(markedSegments('the red bike is here', [[4, 12]])).toEqual([
      { text: 'the ', marked: false },
      { text: 'red bike', marked: true },
      { text: ' is here', marked: false }
    ]);
  });

  it('counts code points, as the API does, not UTF-16 units', () => {
    expect(markedSegments('🎂 cake time', [[2, 6]])).toEqual([
      { text: '🎂 ', marked: false },
      { text: 'cake', marked: true },
      { text: ' time', marked: false }
    ]);
  });

  it('sorts, merges overlaps and clamps ranges that run past the end', () => {
    expect(
      markedSegments('abcdef', [
        [4, 99],
        [1, 3],
        [2, 3]
      ])
    ).toEqual([
      { text: 'a', marked: false },
      { text: 'bc', marked: true },
      { text: 'd', marked: false },
      { text: 'ef', marked: true }
    ]);
  });

  it('keeps a snippet with no usable mark whole', () => {
    expect(markedSegments('plain', [[3, 3]])).toEqual([{ text: 'plain', marked: false }]);
    expect(markedSegments('', [])).toEqual([]);
  });
});
