import { describe, expect, it } from 'vitest';
import { camerasPath, hasCameras } from './cameras';
import type { Cameras } from './types';

const nothing: Cameras = { cameras: [], events: [], partial: [] };

describe('the cameras strip', () => {
  it('asks with the words and the app filter, and not at all without words', () => {
    expect(camerasPath('latest at the cabin', undefined)).toBe('/v1/cameras?q=latest+at+the+cabin');
    expect(camerasPath('a&b', 'ring-detector')).toBe('/v1/cameras?q=a%26b&app=ring-detector');
    expect(camerasPath('', undefined)).toBeNull();
  });

  it('is shown only when there is something to show or to say', () => {
    expect(hasCameras(null)).toBe(false);
    expect(hasCameras(nothing)).toBe(false);
    expect(hasCameras({ ...nothing, partial: ['ring-detector'] })).toBe(true);
    const camera = { id: 'c', name: 'Porch', place: '', picture_at: null, picture: null };
    expect(hasCameras({ ...nothing, cameras: [camera] })).toBe(true);
  });
});
