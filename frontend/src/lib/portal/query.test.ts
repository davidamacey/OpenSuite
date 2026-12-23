import { describe, expect, it } from 'vitest';
import {
  askBody,
  readQuery,
  toParams,
  toggleKind,
  toggleSpeaker,
  toggleYear,
  yearOf
} from './query';

const read = (text: string) => readQuery(new URLSearchParams(text));

describe('query state', () => {
  it('reads the URL and drops values the API would refuse', () => {
    expect(
      read('q=+bike+&kind=said&kind=bogus&app=openaudio&from=2026-01-01&to=soon&speaker=Sam')
    ).toEqual({
      q: 'bike',
      kind: ['said'],
      app: 'openaudio',
      from: '2026-01-01',
      to: null,
      speaker: 'Sam'
    });
    expect(read('app=nothing').app).toBeNull();
    expect(read('q=' + 'x'.repeat(300)).q).toHaveLength(200);
  });

  it('writes the same names back, and the cursor when there is one', () => {
    const state = read('q=a&kind=said&kind=face&speaker=Sam');
    expect(toParams(state).toString()).toBe('q=a&kind=said&kind=face&speaker=Sam');
    expect(toParams(state, 'next').get('cursor')).toBe('next');
  });

  it('toggles a facet on and off', () => {
    const state = read('q=a');
    expect(toggleKind(toggleKind(state, 'face'), 'face').kind).toEqual([]);
    expect(toggleSpeaker(state, 'Sam').speaker).toBe('Sam');
    expect(toggleSpeaker(toggleSpeaker(state, 'Sam'), 'Sam').speaker).toBeNull();
  });

  it('writes a year as its first and last day, and knows it again', () => {
    const state = toggleYear(read('q=a'), '2025');
    expect([state.from, state.to]).toEqual(['2025-01-01', '2025-12-31']);
    expect(yearOf(state)).toBe('2025');
    expect(yearOf(toggleYear(state, '2025'))).toBeNull();
    expect(yearOf(read('from=2025-01-01&to=2025-03-01'))).toBeNull();
  });

  it('builds the body of a question with the same filters', () => {
    expect(askBody(read('q=who&kind=said&from=2025-01-01'))).toEqual({
      q: 'who',
      filters: { kind: ['said'], from: '2025-01-01' }
    });
  });
});
