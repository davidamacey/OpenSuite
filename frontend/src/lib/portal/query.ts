import { APP_NAMES, KIND_LABELS } from './labels';
import type { AskQuestion, ProducerKey, SearchKind } from './types';

/** The API's own bound on a search or a question. */
export const MAX_QUERY_CHARS = 200;

/** A search as the address bar holds it; the names are the API's query parameters. */
export type SearchState = {
  q: string;
  kind: SearchKind[];
  app: ProducerKey | null;
  from: string | null;
  to: string | null;
  speaker: string | null;
};

const day = (value: string | null) => (value && /^\d{4}-\d{2}-\d{2}$/.test(value) ? value : null);

export function readQuery(params: Pick<URLSearchParams, 'get' | 'getAll'>): SearchState {
  const app = params.get('app');
  return {
    q: (params.get('q') ?? '').trim().slice(0, MAX_QUERY_CHARS),
    kind: params.getAll('kind').filter((k): k is SearchKind => Object.hasOwn(KIND_LABELS, k)),
    app: app && Object.hasOwn(APP_NAMES, app) ? (app as ProducerKey) : null,
    from: day(params.get('from')),
    to: day(params.get('to')),
    speaker: params.get('speaker') || null
  };
}

export function toParams(state: SearchState, cursor?: string): URLSearchParams {
  const params = new URLSearchParams();
  if (state.q) params.set('q', state.q);
  for (const kind of state.kind) params.append('kind', kind);
  for (const name of ['app', 'from', 'to', 'speaker'] as const) {
    const value = state[name];
    if (value) params.set(name, value);
  }
  if (cursor) params.set('cursor', cursor);
  return params;
}

export function toggleKind(state: SearchState, kind: SearchKind): SearchState {
  const on = state.kind.includes(kind);
  return { ...state, kind: on ? state.kind.filter((k) => k !== kind) : [...state.kind, kind] };
}

export function toggleApp(state: SearchState, app: ProducerKey): SearchState {
  return { ...state, app: state.app === app ? null : app };
}

export function toggleSpeaker(state: SearchState, speaker: string): SearchState {
  return { ...state, speaker: state.speaker === speaker ? null : speaker };
}

/** The year the date filter covers exactly, if it does. */
export function yearOf(state: SearchState): string | null {
  const year = state.from?.slice(0, 4);
  return year && state.from === `${year}-01-01` && state.to === `${year}-12-31` ? year : null;
}

export function toggleYear(state: SearchState, year: string): SearchState {
  const on = yearOf(state) === year;
  return { ...state, from: on ? null : `${year}-01-01`, to: on ? null : `${year}-12-31` };
}

export function askBody(state: SearchState): AskQuestion {
  const filters: NonNullable<AskQuestion['filters']> = {};
  if (state.kind.length) filters.kind = state.kind;
  if (state.app) filters.app = state.app;
  if (state.from) filters.from = state.from;
  if (state.to) filters.to = state.to;
  if (state.speaker) filters.speaker = state.speaker;
  return { q: state.q, filters };
}
