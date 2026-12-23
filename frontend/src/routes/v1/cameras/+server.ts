import { callApi, passOn } from '#lib/server/api.ts';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async (event) =>
  passOn(await callApi(event, `/v1/cameras${event.url.search}`));
