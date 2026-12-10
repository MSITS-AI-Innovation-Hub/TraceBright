// The draft's rows have a fixed height from the start, so nothing moves when a section arrives. Each section gets a
// number of lines for its marks; the marks are laid into them, smaller when they would not fit, and what still
// does not fit is counted at the end of the last line (the section's count beside it is always the whole).
import type { BlockMarks, Mark } from "./model";

export type Size = "full" | "small";

const SIZES: Record<Size, { dash: number; mark: number; inner: number; between: number }> = {
  // A part: a dash, then one mark a citation. `inner` is the gap after the dash and between marks.
  full: { dash: 13, mark: 7, inner: 2, between: 7 },
  small: { dash: 7, mark: 4, inner: 1, between: 4 },
};
const MORE = 28;

export interface Piece {
  /** The part's id; the first piece of a part carries its dash. */
  id: string;
  dash: boolean;
  marks: { mark: Mark; index: number }[];
}

export interface Packed {
  size: Size;
  lines: Piece[][];
  /** Marks that did not fit. */
  hidden: number;
}

function lay(blocks: BlockMarks[], width: number, size: Size, limit: number): Packed {
  const s = SIZES[size];
  const lines: Piece[][] = [[]];
  let x = 0;
  let hidden = 0;
  let full = false;
  const room = () => (lines.length === limit ? width - MORE : width);
  const newLine = () => {
    if (lines.length >= limit) return false;
    lines.push([]);
    x = 0;
    return true;
  };
  for (const b of blocks) {
    if (full) {
      hidden += b.marks.length;
      continue;
    }
    const start = x === 0 ? 0 : s.between;
    const first = s.dash + (b.marks.length ? s.inner + s.mark : 0);
    if (x + start + first > room() && x > 0 && !newLine()) {
      full = true;
      hidden += b.marks.length;
      continue;
    }
    x += x === 0 ? 0 : s.between;
    let piece: Piece = { id: b.id, dash: true, marks: [] };
    lines[lines.length - 1].push(piece);
    x += s.dash;
    b.marks.forEach((mark, index) => {
      if (full) {
        hidden += 1;
        return;
      }
      if (x + s.inner + s.mark > room()) {
        if (!newLine()) {
          full = true;
          hidden += 1;
          return;
        }
        piece = { id: b.id, dash: false, marks: [] };
        lines[lines.length - 1].push(piece);
        x -= s.inner;
      }
      piece.marks.push({ mark, index });
      x += s.inner + s.mark;
    });
  }
  return { size, lines: lines.filter((l) => l.length), hidden };
}

/** The marks of a section laid into `limit` lines of `width` pixels. */
export function pack(blocks: BlockMarks[], width: number, limit: number): Packed {
  const lines = Math.max(1, limit);
  const w = Math.max(40, width);
  const full = lay(blocks, w, "full", Number.MAX_SAFE_INTEGER);
  if (full.lines.length <= lines) return full;
  const small = lay(blocks, w, "small", Number.MAX_SAFE_INTEGER);
  if (small.lines.length <= lines) return small;
  return lay(blocks, w, "small", lines);
}

/** The order in which sections get a line more than one, when there is room: the procedure and the authority
 * first, which carry most citations, then the others that usually run long. */
const PRIORITY = [7, 3, 7, 3, 5, 9, 4, 7, 3, 11, 5, 9, 7, 3, 4, 2, 6, 10, 1, 8, 11, 12];

/** Lines for each section's marks, from the lines that fit in all. Every section has at least one. */
export function allot(total: number): number[] {
  const lines = Array(12).fill(1) as number[];
  let extra = Math.max(0, Math.floor(total) - 12);
  let i = 0;
  while (extra > 0 && i < 400) {
    const n = PRIORITY[i % PRIORITY.length];
    lines[n - 1] += 1;
    extra -= 1;
    i += 1;
  }
  return lines;
}
