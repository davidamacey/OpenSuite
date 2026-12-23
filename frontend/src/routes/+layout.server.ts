import { OPENSUITE_REQUIRE_SIGNIN, OPENSUITE_SIGNOUT_URL } from '$app/env/private';
import { signInRequired, signOutLink } from '#lib/portal/access.ts';
import type { LayoutServerLoad } from './$types';

export const load: LayoutServerLoad = () => ({
  signInRequired: signInRequired(OPENSUITE_REQUIRE_SIGNIN),
  signOutUrl: signOutLink(OPENSUITE_SIGNOUT_URL)
});
