import { render } from 'svelte/server';
import { describe, expect, it } from 'vitest';
import type { Context } from '../../portal/types';
import MomentView from './MomentView.svelte';

const context: Context = {
  asset: {
    id: 'a1',
    app: 'ring-detector',
    kind: 'video',
    title: 'Front door',
    captured_at: '2026-11-02T10:00:00Z',
    duration_s: 30
  },
  items: [],
  media: null,
  open: null
};

describe('MomentView, the place in the file', () => {
  const view = (t: number) =>
    render(MomentView, { props: { data: { context, t, problem: null } } }).body;

  it('is named inside the file and not at its start', () => {
    expect(view(12)).toContain('at 0:12');
    expect(view(0)).not.toMatch(/at \d/);
  });
});
