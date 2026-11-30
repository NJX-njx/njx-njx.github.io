export const clamp01 = value => Math.max(0, Math.min(1, value));
export function readPosition(scroll, viewport, documentHeight) {
  const left = Math.max(0, documentHeight - viewport - scroll);
  const band = viewport * .7;
  return scroll + viewport * .3 + (left < band ? (band - 16) * (1 - left / band) : 0);
}
export function activeHeading(tops, position) {
  if (!tops.length) return -1;
  let index = 0;
  for (let i = 0; i < tops.length; i++) if (tops[i] <= position + 1) index = i;
  return index;
}
export function fraction(start, end, position) {
  return end <= start ? Number(position >= end) : clamp01((position - start) / (end - start));
}
export function placeNotes(notes, obstacles, gap = 12) {
  const blocks = [...obstacles].sort((a, b) => a.top - b.top);
  let bottom = -gap;
  return notes.map(note => {
    let top = Math.max(0, note.anchor, bottom + gap);
    for (const block of blocks) {
      if (top < block.bottom + gap && top + note.height > block.top - gap) top = block.bottom + gap;
    }
    bottom = top + note.height;
    return top;
  });
}
