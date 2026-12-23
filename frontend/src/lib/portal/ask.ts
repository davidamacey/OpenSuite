import type { AskEvent, Moment } from './types';

export const RESTING =
  'The answering model is not available right now. Here are the moments that match.';
export const REFUSED =
  'The answering model declined to answer this question. Here are the moments that match.';
const BUSY = 'Ask is busy with other questions. Try again in a moment.';
const CUT_OFF = 'The answer was cut off. Try asking again.';
const FAILED = 'The answer could not be written. Try again in a moment.';

export type AskState = {
  phase: 'waiting' | 'answering' | 'done' | 'failed';
  moments: Moment[];
  text: string;
  cited: number[];
  failure: string | null;
};

export function newAsk(): AskState {
  return { phase: 'waiting', moments: [], text: '', cited: [], failure: null };
}

export function failAsk(state: AskState, failure: string = FAILED): AskState {
  return { ...state, phase: 'failed', failure };
}

export function applyAskEvent(state: AskState, event: AskEvent): AskState {
  switch (event.type) {
    case 'citations':
      return { ...state, moments: event.moments };
    case 'delta':
      return { ...state, phase: 'answering', text: state.text + event.text };
    case 'done':
      return { ...state, phase: 'done', cited: event.cited };
    case 'error':
      if (event.code === 'llm_unavailable') return failAsk(state, RESTING);
      // What was written before a refusal is not an answer.
      if (event.code === 'llm_refused') return failAsk({ ...state, text: '' }, REFUSED);
      return failAsk(state, event.code === 'busy' ? BUSY : FAILED);
  }
}

/** The state once the stream has closed: one that closed early is said to be cut off. */
export function endAsk(state: AskState): AskState {
  return state.phase === 'done' || state.phase === 'failed' ? state : failAsk(state, CUT_OFF);
}

export type CiteSegment = { text: string } | { cite: number };

/** The answer's text with `[2]` and `[1, 3]` made into citations of the `count` moments. */
export function citeSegments(answer: string, count: number): CiteSegment[] {
  const segments: CiteSegment[] = [];
  let text = '';
  let from = 0;
  for (const match of answer.matchAll(/\[(\d+(?:\s*,\s*\d+)*)\]/g)) {
    const numbers = match[1]!.split(',').map(Number);
    if (!numbers.every((n) => n >= 1 && n <= count)) continue;
    text += answer.slice(from, match.index);
    if (text) segments.push({ text });
    segments.push(...numbers.map((cite) => ({ cite })));
    text = '';
    from = match.index + match[0].length;
  }
  text += answer.slice(from);
  if (text) segments.push({ text });
  return segments;
}

/** The numbers the answer cites, each once, in the order it first names them. */
export function citedOrder(answer: string, count: number): number[] {
  const cites = citeSegments(answer, count).flatMap((part) => ('cite' in part ? [part.cite] : []));
  return [...new Set(cites)];
}
