import { EventSourceParserStream } from 'eventsource-parser/stream';
import type { AskEvent } from './types';

const TYPES = new Set<unknown>(['citations', 'delta', 'done', 'error']);

function parse(data: string): AskEvent | null {
  try {
    const value = JSON.parse(data) as { type?: unknown } | null;
    return value && TYPES.has(value.type) ? (value as AskEvent) : null;
  } catch {
    return null;
  }
}

/** The events of an Ask answer. A question is a POST, which `EventSource` cannot send. */
export async function* readAskEvents(
  body: ReadableStream<Uint8Array>
): AsyncGenerator<AskEvent, void> {
  const reader = body
    .pipeThrough(new TextDecoderStream() as ReadableWritablePair<string, Uint8Array>)
    .pipeThrough(new EventSourceParserStream())
    .getReader();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      const event = parse(value.data);
      if (event) yield event;
    }
  } finally {
    await reader.cancel();
  }
}
