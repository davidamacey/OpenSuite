export type Segment = { text: string; marked: boolean };

/**
 * A snippet cut at its marked ranges. The ranges count code points (Python's characters), so the
 * snippet is split the same way rather than by UTF-16 units.
 */
export function markedSegments(snippet: string, marks: [number, number][]): Segment[] {
  const chars = Array.from(snippet);
  const segments: Segment[] = [];
  let done = 0;
  const push = (end: number, marked: boolean) => {
    if (end <= done) return;
    const text = chars.slice(done, end).join('');
    const last = segments.at(-1);
    if (last && last.marked === marked) last.text += text;
    else segments.push({ text, marked });
    done = end;
  };
  for (const [start, end] of [...marks].sort((a, b) => a[0] - b[0])) {
    if (end <= start) continue;
    push(Math.min(start, chars.length), false);
    push(Math.min(end, chars.length), true);
  }
  push(chars.length, false);
  return segments;
}
