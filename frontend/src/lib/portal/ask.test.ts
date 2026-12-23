import { describe, expect, it } from 'vitest';
import { applyAskEvent, citedOrder, citeSegments, endAsk, newAsk, REFUSED, RESTING } from './ask';
import type { Moment } from './types';

const moment = { key: 'a@0-1' } as Moment;

describe('the answer', () => {
  it('takes citations first, then grows with each delta, then is done', () => {
    let state = newAsk();
    expect(state.phase).toBe('waiting');
    state = applyAskEvent(state, { type: 'citations', moments: [moment] });
    state = applyAskEvent(state, { type: 'delta', text: 'Yes ' });
    state = applyAskEvent(state, { type: 'delta', text: '[1].' });
    expect(state).toMatchObject({ phase: 'answering', text: 'Yes [1].', moments: [moment] });
    state = applyAskEvent(state, { type: 'done', cited: [1] });
    expect(endAsk(state)).toMatchObject({ phase: 'done', cited: [1], failure: null });
  });

  it('says the model is not available, without naming one, and keeps the moments', () => {
    expect(RESTING).toBe(
      'The answering model is not available right now. Here are the moments that match.'
    );
    let state = applyAskEvent(newAsk(), { type: 'citations', moments: [moment] });
    state = applyAskEvent(state, { type: 'error', code: 'llm_unavailable' });
    expect(state).toMatchObject({ phase: 'failed', failure: RESTING, moments: [moment] });
  });

  it('says the model declined and drops what it had written', () => {
    let state = applyAskEvent(newAsk(), { type: 'citations', moments: [moment] });
    state = applyAskEvent(state, { type: 'delta', text: 'Half' });
    state = applyAskEvent(state, { type: 'error', code: 'llm_refused' });
    expect(state).toMatchObject({ phase: 'failed', failure: REFUSED, text: '', moments: [moment] });
  });

  it('says so when the stream stops before the end', () => {
    const state = endAsk(applyAskEvent(newAsk(), { type: 'delta', text: 'Half' }));
    expect(state.phase).toBe('failed');
    expect(state.failure).toContain('cut off');
    expect(state.text).toBe('Half');
  });
});

describe('citeSegments', () => {
  it('turns numbered marks into citations, including lists', () => {
    expect(citeSegments('A [1][2], B [2, 1].', 2)).toEqual([
      { text: 'A ' },
      { cite: 1 },
      { cite: 2 },
      { text: ', B ' },
      { cite: 2 },
      { cite: 1 },
      { text: '.' }
    ]);
  });

  it('leaves numbers that cite nothing as text', () => {
    expect(citeSegments('In [2024] and [0] or [3]', 2)).toEqual([
      { text: 'In [2024] and [0] or [3]' }
    ]);
  });
});

describe('citedOrder', () => {
  it('lists the cited moments once each, in the order the answer first names them', () => {
    expect(citedOrder('Latest [10], before that [2, 10] and [1].', 12)).toEqual([10, 2, 1]);
  });

  it('is empty while the answer cites nothing that was given', () => {
    expect(citedOrder('Writing [1', 2)).toEqual([]);
    expect(citedOrder('In [2024]', 2)).toEqual([]);
  });
});
