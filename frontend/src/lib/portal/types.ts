import type { components } from '#lib/api/schema.d.ts';

type Schema = components['schemas'];

export type Moment = Schema['MomentOut'];
export type Cameras = Schema['CamerasOut'];
export type SearchResult = Schema['SearchOut'];
export type Context = Schema['ContextOut'];
export type ContextItem = Schema['ContextItemOut'];
export type Asset = Schema['AssetOut'];
export type SourceStatus = Schema['SourceStatusOut'];
export type IndexStatus = Schema['StatusOut'];
export type AskQuestion = Schema['AskIn'];
export type AskEvent =
  Schema['AskCitations'] | Schema['AskDelta'] | Schema['AskDone'] | Schema['AskFailed'];
type SearchFilters = Schema['SearchFilters'];
export type SearchKind = NonNullable<SearchFilters['kind']>[number];
export type ProducerKey = Asset['app'];
export type Refusal = Schema['ErrorEnvelope'];

/** What the preview of one moment needs, on its own page or over the results. */
export type MomentData = { context: Context | null; t: number; problem: string | null };
