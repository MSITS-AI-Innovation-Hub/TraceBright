// Small line glyphs. Every mark that carries meaning also has a word beside it, so glyphs are hidden from
// screen readers. Drawn on a 12-unit grid (marks) or a 16-unit grid (controls).
import type { ReactNode } from "react";

const S = { fill: "none", stroke: "currentColor", strokeLinecap: "round", strokeLinejoin: "round" } as const;

const GLYPHS: Record<string, [number, ReactNode]> = {
  check: [12, <path {...S} d="M2.4 6.4l2.4 2.4 4.8-5.6" strokeWidth={1.9} />],
  // Needs review, small and solid: the triangle beside the yellow, with no exclamation mark.
  tri: [12, <path d="M6 1.8l5 8.8H1z" fill="currentColor" />],
  // Needs review: the same small solid triangle, never an outlined warning sign.
  miss: [12, <path d="M6 1.8l5 8.8H1z" fill="currentColor" />],
  none: [12, <><circle {...S} cx="6" cy="6" r="4.6" strokeWidth={1.3} /><path {...S} d="M3.6 6h4.8" strokeWidth={1.5} /></>],
  practice: [12, <path d="M6 1.2l4.8 4.8L6 10.8 1.2 6z" fill="currentColor" />],
  edited: [12, <><path {...S} d="M2 10l.6-2.4L8 2.2a1.2 1.2 0 011.7 0l.1.1a1.2 1.2 0 010 1.7L4.4 9.4z" strokeWidth={1.3} /><path {...S} d="M1.8 10.6h8.4" strokeWidth={1.2} /></>],
  in_force: [12, <circle cx="6" cy="6" r="4.6" fill="currentColor" />],
  old_edition: [12, <><circle {...S} cx="6" cy="6" r="4.4" strokeWidth={1.3} /><path d="M6 1.6a4.4 4.4 0 010 8.8z" fill="currentColor" /></>],
  unknown: [12, <circle {...S} cx="6" cy="6" r="4.4" strokeWidth={1.3} strokeDasharray="2 1.6" />],
  proposed: [12, <><circle {...S} cx="6" cy="6" r="4.4" strokeWidth={1.3} strokeDasharray="2 1.6" /><circle cx="6" cy="6" r="1.4" fill="currentColor" /></>],
  repealed: [12, <><circle {...S} cx="6" cy="6" r="4.4" strokeWidth={1.3} /><path {...S} d="M3 9l6-6" strokeWidth={1.3} /></>],
  synthetic: [12, <rect {...S} x="1.8" y="1.8" width="8.4" height="8.4" rx="1" strokeWidth={1.3} strokeDasharray="2.2 1.5" />],
  flag: [12, <path {...S} d="M2.6 11V1.6M2.6 2h6.6L7.6 4.4l1.6 2.4H2.6" strokeWidth={1.3} />],
  question: [12, <><circle {...S} cx="6" cy="6" r="4.8" strokeWidth={1.2} /><path {...S} d="M4.5 4.6a1.6 1.6 0 113 .7c-.6.4-1.5.7-1.5 1.6" strokeWidth={1.3} /><circle cx="6" cy="8.7" r=".8" fill="currentColor" /></>],
  conflict: [12, <path {...S} d="M2 4.4h8M2 7.6h8M7.6 1.8L4.4 10.2" strokeWidth={1.3} />],
  thin: [12, <><circle {...S} cx="6" cy="6" r="4.6" strokeWidth={1.2} /><path {...S} d="M6 3.6v2.6" strokeWidth={1.4} /></>],
  number: [12, <path {...S} d="M4.6 1.8L3.4 10.2M8.6 1.8L7.4 10.2M2 4.4h8.4M1.6 7.6h8.4" strokeWidth={1.2} />],
  read: [12, <><path {...S} d="M1.5 2.6c1.6-.6 3.2-.4 4.5.6 1.3-1 2.9-1.2 4.5-.6v7c-1.6-.6-3.2-.4-4.5.6-1.3-1-2.9-1.2-4.5-.6z" strokeWidth={1.2} /><path {...S} d="M6 3.2v6.9" strokeWidth={1.1} /></>],
  search: [12, <><circle {...S} cx="5.2" cy="5.2" r="3.4" strokeWidth={1.3} /><path {...S} d="M7.8 7.8l2.6 2.6" strokeWidth={1.4} /></>],
  plan: [12, <path {...S} d="M2 3h8M2 6h5.5M2 9h7" strokeWidth={1.3} />],
  section: [12, <><rect {...S} x="2" y="1.4" width="8" height="9.2" rx="1.2" strokeWidth={1.2} /><path {...S} d="M4 4.2h4M4 6.2h4M4 8.2h2.4" strokeWidth={1.1} /></>],
  notice: [12, <><circle {...S} cx="6" cy="6" r="4.8" strokeWidth={1.2} /><path {...S} d="M6 5.4v3" strokeWidth={1.4} /><circle cx="6" cy="3.7" r=".8" fill="currentColor" /></>],
  fail: [12, <><circle {...S} cx="6" cy="6" r="4.8" strokeWidth={1.2} /><path {...S} d="M4.2 4.2l3.6 3.6M7.8 4.2L4.2 7.8" strokeWidth={1.3} /></>],
  dot: [12, <circle cx="6" cy="6" r="3" fill="currentColor" />],
  back: [16, <path {...S} d="M10 3.5L5.5 8l4.5 4.5" strokeWidth={1.7} />],
  next: [16, <path {...S} d="M6 3.5L10.5 8 6 12.5" strokeWidth={1.7} />],
  close: [16, <path {...S} d="M4 4l8 8M12 4l-8 8" strokeWidth={1.6} />],
  download: [16, <path {...S} d="M8 2.5v7.5M4.8 7l3.2 3.2L11.2 7M3 13.2h10" strokeWidth={1.6} />],
  external: [12, <path {...S} d="M5 2.5H2.5v7h7V7M7 2h3v3M10 2L5.6 6.4" strokeWidth={1.2} />],
  chevron: [12, <path {...S} d="M4.5 2.5L8 6l-3.5 3.5" strokeWidth={1.5} />],
  plus: [16, <path {...S} d="M8 3v10M3 8h10" strokeWidth={1.6} />],
  minus: [16, <path {...S} d="M3 8h10" strokeWidth={1.6} />],
  note: [16, <path {...S} d="M3 2.5h10v8l-3 3H3zM10 13.5v-3h3" strokeWidth={1.5} />],
  undo: [16, <path {...S} d="M5.5 3.5L2.5 6.5l3 3M2.5 6.5h7a3.5 3.5 0 010 7H6" strokeWidth={1.5} />],
  trash: [16, <path {...S} d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.6 8.5h5.8l.6-8.5" strokeWidth={1.5} />],
  more: [16, <><circle cx="3.5" cy="8" r="1.3" fill="currentColor" /><circle cx="8" cy="8" r="1.3" fill="currentColor" /><circle cx="12.5" cy="8" r="1.3" fill="currentColor" /></>],
  pencil: [16, <path {...S} d="M10.8 2.8l2.4 2.4-7.6 7.6-3 .6.6-3zM9.4 4.2l2.4 2.4" strokeWidth={1.5} />],
  find: [16, <><circle {...S} cx="7" cy="7" r="4.5" strokeWidth={1.6} /><path {...S} d="M10.5 10.5l3 3" strokeWidth={1.7} /></>],
  warning: [16, <><path {...S} d="M8 2.2l6.2 11H1.8z" strokeWidth={1.5} /><path {...S} d="M8 6.5v3.2M8 11.6v.1" strokeWidth={1.6} /></>],
  play: [16, <path d="M5 3.2v9.6L12.6 8z" fill="currentColor" />],
  pause: [16, <path d="M4.5 3.5h2.4v9H4.5zM9.1 3.5h2.4v9H9.1z" fill="currentColor" />],
  restart: [16, <path {...S} d="M3.5 8a4.5 4.5 0 1 0 1.3-3.2M3.4 2.6v2.6H6" strokeWidth={1.6} />],
  key: [16, <><circle {...S} cx="5.5" cy="10.5" r="3" strokeWidth={1.5} /><path {...S} d="M7.6 8.4L13 3M11 5l1.6 1.6" strokeWidth={1.5} /></>],
  // The home page: a procedure not started, and attaching a file.
  ring: [12, <circle {...S} cx="6" cy="6" r="4.2" strokeWidth={1.3} />],
  // An archived draft: a box with its lid, kept, not thrown away.
  archive: [12, <path {...S} d="M1.6 2.4h8.8v2.4H1.6zM2.4 4.8v4.8h7.2V4.8M4.8 6.8h2.4" strokeWidth={1.2} />],
  clip: [16, <path {...S} d="M10.5 4.5l-4.6 4.6a1.4 1.4 0 002 2l5-5a2.8 2.8 0 00-4-4l-5 5a4.2 4.2 0 006 6l4.2-4.2" strokeWidth={1.4} />],
  // The side menu, one glyph for each page, in the same line as the controls above.
  home: [16, <path {...S} d="M2.5 7.2L8 2.6l5.5 4.6M4 6.1v7.4h8V6.1M6.6 13.5V10h2.8v3.5" strokeWidth={1.5} />],
  procedures: [16, <path {...S} d="M2.6 4h.8M2.6 8h.8M2.6 12h.8M6 4h7.4M6 8h7.4M6 12h7.4" strokeWidth={1.5} />],
  drafts: [16, <path {...S} d="M4 1.9h5l3 3v9.2H4zM9 1.9v3h3M6.2 8.2h3.6M6.2 10.8h3.6" strokeWidth={1.4} />],
  library: [16, <path {...S} d="M2.8 2.8v10.6M5.6 2.8v10.6M8.4 2.8v10.6M10.7 3.3l2.6 9.9" strokeWidth={1.5} />],
  lessons: [16, <path {...S} d="M8 2.2l5.8 5.8L8 13.8 2.2 8z" strokeWidth={1.4} />],
  methodology: [16, <path {...S} d="M2.5 2.5h4v4h-4zM9.5 9.5h4v4h-4zM4.5 6.5v5h5" strokeWidth={1.4} />],
  settings: [16, <><path {...S} d="M2.5 5h5.4M11.6 5h1.9M2.5 11h1.9M8.1 11h5.4" strokeWidth={1.5} /><circle {...S} cx="9.75" cy="5" r="1.75" strokeWidth={1.4} /><circle {...S} cx="6.25" cy="11" r="1.75" strokeWidth={1.4} /></>],
  // Opening and collapsing the side menu: a panel with its side drawn.
  sidebar: [16, <><rect {...S} x="2" y="2.6" width="12" height="10.8" rx="2" strokeWidth={1.4} /><path {...S} d="M6.3 2.6v10.8" strokeWidth={1.4} /></>],
};

export type IconName = keyof typeof GLYPHS;

export function Icon({ name, size, className }: { name: IconName; size?: number; className?: string }) {
  const [grid, body] = GLYPHS[name] ?? GLYPHS.dot;
  return (
    <svg
      className={className ? `icon ${className}` : "icon"}
      viewBox={`0 0 ${grid} ${grid}`}
      width={size}
      height={size}
      aria-hidden="true"
      focusable="false"
    >
      {body}
    </svg>
  );
}

/** The mark: a T whose crossbar is the lamp, a bar across the top, with an ink stem under its centre. Drawn
 * on a 16 grid, so show it at 16 or 32 px to keep every edge on a whole pixel. The stem starts under the
 * bar so no seam shows where they meet. One place to change it (brand/). On a dark ground set `color` to
 * white. */
export function BrandMark({ className }: { className?: string }) {
  return (
    <svg className={className ? `brand-mark ${className}` : "brand-mark"} viewBox="0 0 16 16" aria-hidden="true" focusable="false">
      <path d="M6 4h4v11a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1z" fill="currentColor" />
      <rect width="16" height="5" rx="1" fill="var(--brand-lamp)" />
    </svg>
  );
}
