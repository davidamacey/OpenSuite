import { callApi, passOn } from '$lib/server/api';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async (event) =>
  passOn(await callApi(event, `/v1/search${event.url.search}`));
