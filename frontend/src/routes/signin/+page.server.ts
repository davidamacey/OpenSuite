import { fail, redirect } from '@sveltejs/kit';
import { safeNext } from '#lib/portal/access.ts';
import { signIn, signOut } from '#lib/server/session.ts';
import type { Actions, PageServerLoad } from './$types';

export const load: PageServerLoad = ({ url }) => ({ next: safeNext(url.searchParams.get('next')) });

// The forms' way in when the page's script does not run; with script they use /v1/session.
export const actions: Actions = {
  signin: async (event) => {
    const form = await event.request.formData();
    const result = await signIn(event, String(form.get('passphrase') ?? ''));
    if (result.ok) redirect(303, safeNext(String(form.get('next') ?? '')));
    return fail(result.status, { message: result.message, retryAfter: result.retryAfter });
  },
  signout: async (event) => {
    await signOut(event);
    redirect(303, '/');
  }
};
