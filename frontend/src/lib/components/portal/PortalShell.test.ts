import { createRawSnippet } from 'svelte';
import { render } from 'svelte/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import PortalShell from './PortalShell.svelte';

const page = vi.hoisted(() => ({
  data: {} as { signInRequired: boolean; signOutUrl: string | null },
  state: {},
  url: new URL('http://suite.home.example.org/search')
}));
vi.mock('$app/state', () => ({ page }));

const nav = () => {
  const children = createRawSnippet(() => ({ render: () => '<p>body</p>' }));
  const { body } = render(PortalShell, { props: { title: 'Search', children } });
  return body.slice(body.indexOf('<nav'), body.indexOf('</nav>'));
};

describe('PortalShell, signing out', () => {
  beforeEach(() => {
    page.data = { signInRequired: true, signOutUrl: null };
  });

  it('ends its own session with a form when it asks people to sign in', () => {
    expect(nav()).toContain('action="/signin?/signout"');
    expect(nav()).toContain('Sign out');
  });

  it('offers no sign-out when nobody signs in', () => {
    page.data.signInRequired = false;
    expect(nav()).not.toContain('Sign out');
    expect(nav()).not.toContain('<form');
  });

  it.each([true, false])('links to the gate’s sign-out, sign-in required: %s', (required) => {
    page.data = { signInRequired: required, signOutUrl: 'https://auth.home.example.org/logout' };
    expect(nav()).toContain('href="https://auth.home.example.org/logout"');
    expect(nav()).not.toContain('<form');
  });
});
