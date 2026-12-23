import { render } from 'svelte/server';
import { describe, expect, it } from 'vitest';
import type { AppCardData } from '../api/types';
import AppCard from './AppCard.svelte';

const app: AppCardData = {
  id: 'hearth',
  name: 'Hearth',
  description: 'The family AI chat.',
  icon: 'chat',
  status: 'up',
  status_label: 'Up',
  checked_at: null,
  url: 'https://hearth.home.example.org/'
};

describe('AppCard', () => {
  // The API puts an app's open_url here; the card must not build an address of its own.
  it('opens the address the API served, as it is', () => {
    const { body } = render(AppCard, { props: { app, checked: '' } });
    expect([...body.matchAll(/href="([^"]*)"/g)].map((match) => match[1])).toEqual([app.url]);
  });
});
