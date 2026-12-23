import type { Attachment } from 'svelte/attachments';

// A server-rendered picture or player may load, or fail, before the page's script arrives. These
// look at where the element already is, then listen. Inline `onload`/`onerror` would not do: what
// Svelte writes into the server's HTML to replay them is refused by the content security policy.

export function brokenImage(report: () => void): Attachment<HTMLImageElement> {
  return (image) => {
    if (image.complete && image.naturalWidth === 0) report();
    image.addEventListener('error', report);
    return () => image.removeEventListener('error', report);
  };
}

/** Start a player at a position once it knows its length, and say when it cannot play. */
export function startingAt(position: number, failed: () => void): Attachment<HTMLMediaElement> {
  return (player) => {
    const seek = () => (player.currentTime = position);
    if (player.error) failed();
    else if (player.readyState >= HTMLMediaElement.HAVE_METADATA) seek();
    else player.addEventListener('loadedmetadata', seek, { once: true });
    player.addEventListener('error', failed);
    return () => {
      player.removeEventListener('loadedmetadata', seek);
      player.removeEventListener('error', failed);
    };
  };
}
