import { OPENSUITE_SIGNOUT_URL } from '$app/env/private';
import { signOutLink } from '#lib/portal/access.ts';
import type { LayoutServerLoad } from './$types';

export const load: LayoutServerLoad = () => ({ signOutUrl: signOutLink(OPENSUITE_SIGNOUT_URL) });
