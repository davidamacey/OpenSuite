import { describe, expect, it } from 'vitest';
import { allowMedia, canPlayAt, captionsVtt, playerTime } from './media';
import type { ContextItem } from './types';

const excerpt = 'http://pc:5473/api/v1/recordings/x/excerpt?start_s=754&end_s=874';
const whole = 'http://pc:5173/media/file.mp4?signature=abc';

describe('player time', () => {
  it('does not seek again in an excerpt that already starts at the moment', () => {
    expect(playerTime(excerpt, 754)).toBe(0);
    expect(playerTime(excerpt, 760)).toBe(6);
  });

  it('seeks to the second in a whole file', () => {
    expect(playerTime(whole, 754)).toBe(754);
  });

  it('knows which lines an excerpt holds', () => {
    expect(canPlayAt(excerpt, 700)).toBe(false);
    expect(canPlayAt(excerpt, 800)).toBe(true);
    expect(canPlayAt(excerpt, 874)).toBe(false);
    expect(canPlayAt(whole, 0)).toBe(true);
  });
});

describe('allowMedia', () => {
  const csp = "default-src 'self'; media-src 'self'; base-uri 'none'";

  it('adds the origins of the apps that have players, as the app list gives them', () => {
    const apps = [
      { id: 'openaudio', url: 'http://pc:5473/' },
      { id: 'opentranscribe', url: 'https://pc:5173/' },
      { id: 'openprocessor', url: 'https://pc:5284/' },
      { id: 'hearth', url: 'http://pc:8010/' }
    ];
    expect(allowMedia(csp, apps)).toBe(
      "default-src 'self'; media-src 'self' http://pc:5473 https://pc:5173; base-uri 'none'"
    );
  });

  it('leaves the policy alone when there is nothing to add', () => {
    expect(allowMedia(csp, [{ id: 'openaudio', url: null }])).toBe(csp);
  });
});

describe('captionsVtt', () => {
  const line = (start_s: number | null, text: string, kind: ContextItem['kind'] = 'transcript') =>
    ({
      kind,
      start_s,
      end_s: start_s === null ? null : start_s + 5,
      text,
      speaker: 'Sam'
    }) as ContextItem;

  it('times the lines for the player and keeps their text from forging cues', () => {
    const items = [line(700, 'before'), line(760.5, 'a <b>\n\n--> & c'), line(null, 'untimed')];
    expect(captionsVtt(excerpt, items)).toBe(
      'WEBVTT\n\n00:00:06.500 --> 00:00:11.500\nSam: a &lt;b&gt; --&gt; &amp; c\n'
    );
  });

  it('keeps the hours of a whole file and leaves out what was not said', () => {
    expect(captionsVtt(whole, [line(3723, 'late'), line(1, 'a bell', 'event')])).toBe(
      'WEBVTT\n\n01:02:03.000 --> 01:02:08.000\nSam: late\n'
    );
  });
});
