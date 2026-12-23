import { callApi, passOn } from '#lib/server/api.ts';
import { refuseUnlessJson } from '#lib/server/session.ts';
import type { RequestHandler } from './$types';

// Longer than the API's own limit on an answer, so the API's message arrives first.
const ANSWER_TIMEOUT_MS = 150_000;

export const POST: RequestHandler = async (event) => {
  const refused = refuseUnlessJson(event.request);
  if (refused) return refused;
  const answer = await callApi(event, '/v1/ask', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: await event.request.text(),
    // A visitor who leaves stops the answer being written.
    signal: AbortSignal.any([event.request.signal, AbortSignal.timeout(ANSWER_TIMEOUT_MS)])
  });
  return passOn(answer, { 'x-accel-buffering': 'no' });
};
