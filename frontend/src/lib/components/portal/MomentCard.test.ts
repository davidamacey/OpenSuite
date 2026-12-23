import { render } from 'svelte/server';
import { describe, expect, it } from 'vitest';
import type { Moment } from '../../portal/types';
import MomentCard from './MomentCard.svelte';

const moment = (has_thumbnail: boolean): Moment => ({
  key: 'one',
  asset: {
    id: 'a1',
    app: 'opentranscribe',
    kind: 'recording',
    title: 'Budget meeting',
    captured_at: '2026-11-02T10:00:00Z',
    duration_s: 600
  },
  start_s: 0,
  end_s: 5,
  snippet: 'Budget meeting',
  marks: [],
  reasons: ['title'],
  speaker: 'Alex',
  person: null,
  has_thumbnail,
  open: null
});

// `visual` is how Ask shows what its answer cites; search results leave it off.
describe.each([true, false])('MomentCard, visual %s', (visual) => {
  const card = (has_thumbnail: boolean) =>
    render(MomentCard, { props: { moment: moment(has_thumbnail), number: 1, visual } }).body;

  it('has no picture area for a moment without a picture', () => {
    const body = card(false);
    expect(body).not.toContain('<img');
    expect(body).not.toContain('thumb');
    expect(body).not.toContain('<svg');
    expect(body).toContain('Budget meeting');
  });

  it('shows the picture of a moment that has one', () => {
    expect(card(true)).toContain('src="/v1/assets/a1/thumbnail"');
  });
});
