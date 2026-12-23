import type { Moment, ProducerKey, SearchKind, SourceStatus } from './types';

// Typed by the contract's value lists: a value added there fails the type check until it is named.
export const APP_NAMES: Record<ProducerKey, string> = {
  opentranscribe: 'OpenTranscribe',
  openaudio: 'OpenAudio',
  openprocessor: 'OpenProcessor',
  'ring-detector': 'Ring Detector',
  openpapers: 'OpenPapers'
};

export const KIND_LABELS: Record<SearchKind, string> = {
  said: 'Said',
  sound: 'Sounds',
  photo: 'Photos',
  video: 'Video',
  face: 'Faces',
  text: 'Text',
  doc: 'Documents'
};

export const REASON_LABELS: Record<Moment['reasons'][number], string> = {
  said: 'Said',
  summary: 'Summary',
  sound: 'Sound',
  label: 'Label',
  face: 'Face',
  object: 'Object',
  text: 'Text in picture',
  title: 'Title',
  doc: 'Document'
};

export const SOURCE_STATES: Record<SourceStatus['state'], string> = {
  ok: 'Up to date',
  never: 'Not synced yet',
  backing_off: 'Trying again later',
  auth_failed: 'Sign-in refused',
  delete_guard: 'Paused to protect the index'
};

export function appName(key: string): string {
  return (APP_NAMES as Record<string, string>)[key] ?? key;
}
