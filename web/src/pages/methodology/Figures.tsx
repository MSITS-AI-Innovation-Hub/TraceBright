// The Methodology page's two figures, drawn in SVG with real text so they stay sharp, scale with the page and
// read aloud from their title and description. Drawn for a 1040-unit column: one unit a pixel at 1280 wide.
import { useId } from "react";

const INK = "var(--ink)";
const INK_2 = "var(--ink-2)";
const INK_3 = "var(--ink-3)";
const EDGE = "#8894a4";
const LANE = "var(--page-soft)";

function Arrowhead({ id }: { id: string }) {
  return (
    <defs>
      <marker id={id} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
        <path d="M0.5 0.8L7 4 0.5 7.2" fill="none" stroke={INK_3} strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
      </marker>
    </defs>
  );
}

/** The small solid mark of a quote found word for word: yellow, an ink edge, an ink tick. */
export function FoundMark({ cx, cy }: { cx: number; cy: number }) {
  return (
    <g className="fig-found">
      <circle cx={cx} cy={cy} r="7.5" fill="var(--found)" stroke={INK} strokeWidth="1" />
      <path d={`M${cx - 3.4} ${cy + 0.3}l2.3 2.3 4.4-5`} fill="none" stroke={INK} strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
    </g>
  );
}

// Figure 1: seven steps across, three lanes down (models, code, staff).
const STEP = 148.57;
const BOX = 134.6;
const col = (i: number) => 7 + i * STEP;

const STEPS = ["Search", "Plan", "Read", "Write", ["Edit and", "claim check"], "Check", "Ready"] as const;

type Box = { step: number; title: string; lines: string[]; found?: boolean };

const MODEL: Box[] = [
  { step: 1, title: "Lead", lines: ["plans the lines", "of research"] },
  { step: 2, title: "Researchers", lines: ["read in parallel,", "hand in quotes"] },
  { step: 3, title: "6 writers", lines: ["write 11 of the 12", "sections in parallel"] },
  { step: 4, title: "Second reading", lines: ["editor: whole draft;", "claim check: each", "part and its quotes"] },
];

const CODE: Box[] = [
  { step: 0, title: "Library search", lines: ["by meaning, for each", "kind of source;", "staff lessons too"] },
  { step: 2, title: "Quote check", lines: ["fetches sections;", "refuses a quote", "not in its section"], found: true },
  { step: 3, title: "Section check", lines: ["each section as it", "lands; builds", "section 3"], found: true },
  { step: 4, title: "Apply", lines: ["edits handed in;", "a doubt becomes", "an open item"] },
  { step: 5, title: "Final check", lines: ["every quote again,", "every number;", "open items tidied"], found: true },
  { step: 6, title: "Edit check", lines: ["each staff edit is", "checked again"], found: true },
];

export function StepsFigure() {
  const id = `fig${useId().replace(/[^A-Za-z0-9_-]/g, "")}`;
  const arrow = `url(#${id}-ah)`;
  const line = (x1: number, y1: number, x2: number, y2: number) => (
    <line key={`${x1}-${y1}-${y2}`} x1={x1} y1={y1} x2={x2} y2={y2} stroke={INK_3} strokeWidth="1.4" markerEnd={arrow} />
  );
  return (
    <svg viewBox="0 0 1040 448" role="img" aria-labelledby={`${id}-t`} aria-describedby={`${id}-d`}>
      <title id={`${id}-t`}>From request to draft, in seven steps</title>
      <desc id={`${id}-d`}>
        1 Search: code searches the library by meaning, for each kind of source, and recalls staff lessons. 2 Plan: the lead
        model plans the lines of research. 3 Read: researcher models read in parallel and hand in quotes; code fetches each
        section and refuses a quote that is not in it. 4 Write: six writer models write 11 of the 12 sections in parallel;
        code checks each section as it lands and builds section 3. 5 Edit and claim check: an editor model reads the whole
        draft and a claim check reads each part with its quotes; code applies the edits, and a doubt becomes an open item.
        6 Check: code checks every quote and every number again. 7 Ready: staff review, edit and finalize, and download the
        Word file; code checks each edit again.
      </desc>
      <Arrowhead id={`${id}-ah`} />
      {(["Model", "Code", "Staff"] as const).map((lane, i) => (
        <g key={lane}>
          <rect x="0" y={70 + i * 126} width="1040" height="118" rx="8" fill={LANE} />
          <text x="12" y={87 + i * 126} fontSize="12" fontWeight="600" fill={INK_3}>
            {lane}
          </text>
        </g>
      ))}
      <line x1="18" y1="13" x2="1032" y2="13" stroke="var(--ink-4)" strokeWidth="1.4" markerEnd={arrow} />
      {STEPS.map((name, i) => (
        <g key={i}>
          <circle cx={col(i) + 11} cy="13" r="11" fill={INK} stroke="#fff" strokeWidth="3" />
          <text x={col(i) + 11} y="17.2" fontSize="12" fontWeight="650" fill="#fff" textAnchor="middle">
            {i + 1}
          </text>
          {(typeof name === "string" ? [name] : name).map((part, j) => (
            <text key={j} x={col(i)} y={45 + j * 16} fontSize="14" fontWeight="650" fill={INK}>
              {part}
            </text>
          ))}
        </g>
      ))}
      {MODEL.map((b) => (
        <g key={b.title}>
          <rect x={col(b.step) + 0.5} y="94.5" width={BOX - 1} height="83" rx="7" fill="#fff" stroke={EDGE} />
          <text x={col(b.step) + 10} y="114" fontSize="12.5" fontWeight="650" fill={INK}>
            {b.title}
          </text>
          {b.lines.map((l, j) => (
            <text key={j} x={col(b.step) + 10} y={131 + j * 15} fontSize="12" fill={INK_2}>
              {l}
            </text>
          ))}
        </g>
      ))}
      {CODE.map((b) => (
        <g key={b.title}>
          <rect x={col(b.step)} y="220" width={BOX} height="84" rx="7" fill={INK} />
          <text x={col(b.step) + 10} y="240" fontSize="12.5" fontWeight="650" fill="#fff">
            {b.title}
          </text>
          {b.lines.map((l, j) => (
            <text key={j} x={col(b.step) + 10} y={257 + j * 15} fontSize="12" fill="rgba(255,255,255,0.8)">
              {l}
            </text>
          ))}
          {b.found && <FoundMark cx={col(b.step) + BOX - 15} cy={235} />}
        </g>
      ))}
      <rect x={col(6) + 0.75} y="346.75" width={BOX - 1.5} height="82.5" rx="7" fill="#fff" stroke={INK} strokeWidth="1.5" />
      <text x={col(6) + 10} y="366" fontSize="12.5" fontWeight="650" fill={INK}>
        Staff
      </text>
      <text x={col(6) + 10} y="383" fontSize="12" fill={INK_2}>
        review and edit,
      </text>
      <text x={col(6) + 10} y="398" fontSize="12" fill={INK_2}>
        finalize, Word
      </text>
      {[2, 3].flatMap((i) => [line(col(i) + 74.3, 181, col(i) + 74.3, 217), line(col(i) + 60.3, 217, col(i) + 60.3, 181)])}
      {line(col(4) + 67.3, 181, col(4) + 67.3, 217)}
      {line(col(6) + 67.3, 343, col(6) + 67.3, 307)}
    </svg>
  );
}

// Figure 2: what the application runs on, on the default setup.
type Part = { x: number; y: number; w: number; title: string; sub: string; staff?: boolean };

const PARTS: Part[] = [
  { x: 0, y: 88, w: 136, title: "Staff browser", sub: "access key", staff: true },
  { x: 178, y: 88, w: 166, title: "Web page", sub: "Amplify Hosting" },
  { x: 364, y: 88, w: 166, title: "API", sub: "Lambda, key check" },
  { x: 550, y: 88, w: 190, title: "Agent runtime", sub: "Bedrock AgentCore" },
  { x: 364, y: 182, w: 180, title: "Library and drafts", sub: "S3: sources, runs, lessons" },
  { x: 560, y: 182, w: 180, title: "Search by meaning", sub: "Bedrock Knowledge Base" },
  { x: 820, y: 88, w: 220, title: "Models", sub: "Haiku 5.5, Sonnet 5.5" },
];

export function RunsOnFigure() {
  const id = `fig${useId().replace(/[^A-Za-z0-9_-]/g, "")}`;
  const arrow = `url(#${id}-ah)`;
  const path = (d: string) => <path key={d} d={d} fill="none" stroke={INK_3} strokeWidth="1.4" markerEnd={arrow} />;
  return (
    <svg viewBox="0 0 1040 262" role="img" aria-labelledby={`${id}-t`} aria-describedby={`${id}-d`}>
      <title id={`${id}-t`}>What TraceBright runs on</title>
      <desc id={`${id}-d`}>
        A staff browser opens the web page on Amplify Hosting and calls the API on Lambda, which checks the access key and
        starts the agent runtime on Bedrock AgentCore, all on AWS. The runtime reads the library and writes drafts and lessons
        in S3, searches by meaning with a Bedrock Knowledge Base, and sends the request and its sources to the models, Haiku
        5.5 and Sonnet 5.5.
      </desc>
      <Arrowhead id={`${id}-ah`} />
      <rect x="160" y="44" width="600" height="212" rx="10" fill={LANE} stroke="var(--page-line)" strokeDasharray="5 4" />
      <text x="174" y="66" fontSize="12" fontWeight="600" fill={INK_3}>
        AWS · us-east-1
      </text>
      {PARTS.map((p) => (
        <g key={p.title}>
          <rect
            x={p.x + 0.75}
            y={p.y + 0.75}
            width={p.w - 1.5}
            height="58.5"
            rx="7"
            fill="#fff"
            stroke={p.staff ? INK : EDGE}
            strokeWidth={p.staff ? 1.5 : 1}
          />
          <text x={p.x + 12} y={p.y + 25} fontSize="13" fontWeight="650" fill={INK}>
            {p.title}
          </text>
          <text x={p.x + 12} y={p.y + 43} fontSize="12" fill={INK_3}>
            {p.sub}
          </text>
        </g>
      ))}
      {path("M139 118H174")}
      {path("M347 118H360")}
      {path("M533 118H546")}
      {path("M600 151V166H454V178")}
      {path("M650 151V178")}
      {path("M690 85V24H930V84")}
      <rect x="736" y="14" width="148" height="20" fill="#fff" />
      <text x="810" y="28" fontSize="12" fill={INK_2} textAnchor="middle">
        request and its sources
      </text>
    </svg>
  );
}
