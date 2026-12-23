import { describe, expect, it } from 'vitest';
import { readAskEvents } from './sse';

function streamOf(...chunks: (string | Uint8Array)[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(typeof chunk === 'string' ? encoder.encode(chunk) : chunk);
      }
      controller.close();
    }
  });
}

async function collect(body: ReadableStream<Uint8Array>) {
  const events = [];
  for await (const event of readAskEvents(body)) events.push(event);
  return events;
}

describe('readAskEvents', () => {
  it('reads events that arrive split across chunks and skips keep-alive comments', async () => {
    const body = streamOf(
      ': ping\n\nevent: delta\ndata: {"type":"del',
      'ta","text":"Hel"}\n\nevent: done\ndata: {"type":"done","cited":[1]}\n\n'
    );
    expect(await collect(body)).toEqual([
      { type: 'delta', text: 'Hel' },
      { type: 'done', cited: [1] }
    ]);
  });

  it('keeps a character whole when its bytes are split', async () => {
    const bytes = new TextEncoder().encode('data: {"type":"delta","text":"é"}\n\n');
    const cut = bytes.indexOf(0xc3) + 1;
    expect(await collect(streamOf(bytes.slice(0, cut), bytes.slice(cut)))).toEqual([
      { type: 'delta', text: 'é' }
    ]);
  });

  it('ignores data that is not one of the four events', async () => {
    const body = streamOf('data: not json\n\ndata: {"type":"other"}\n\ndata: null\n\n');
    expect(await collect(body)).toEqual([]);
  });
});
