// When a quote is not in its section: the closest run of words in the section, and which words differ,
// so staff can compare the two in place. Worked out here in the browser from the section text.

export interface Word {
  text: string;
  start: number;
  end: number;
}

const key = (w: string) => w.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]/g, "");

function wordsOf(text: string): Word[] {
  const out: Word[] = [];
  const re = /\S+/g;
  for (let m = re.exec(text); m; m = re.exec(text)) out.push({ text: m[0], start: m.index, end: m.index + m[0].length });
  return out;
}

/** The [start, end) range of the words in `text` that best match `quote`, or null when fewer than
 * 40 in 100 of the quote's words are there. */
export function closestWords(text: string, quote: string): [number, number] | null {
  const words = wordsOf(text);
  const wanted = wordsOf(quote).map((w) => key(w.text)).filter(Boolean);
  if (words.length === 0 || wanted.length === 0) return null;
  const n = Math.min(wanted.length, words.length);
  const need = new Map<string, number>();
  for (const w of wanted) need.set(w, (need.get(w) ?? 0) + 1);
  const have = new Map<string, number>();
  let score = 0;
  const add = (k: string, d: number) => {
    const before = Math.min(have.get(k) ?? 0, need.get(k) ?? 0);
    have.set(k, (have.get(k) ?? 0) + d);
    const after = Math.min(have.get(k) ?? 0, need.get(k) ?? 0);
    score += after - before;
  };
  const keys = words.map((w) => key(w.text));
  for (let i = 0; i < n; i++) add(keys[i], 1);
  let best = { score, at: 0 };
  for (let i = n; i < keys.length; i++) {
    add(keys[i], 1);
    add(keys[i - n], -1);
    if (score > best.score) best = { score, at: i - n + 1 };
  }
  if (best.score / wanted.length < 0.4) return null;
  // Near the best window, the run of words that shares the longest ordered run with the quote, and no
  // more words than it needs.
  const lcs = (from: number, to: number) => {
    const row = new Array(to - from + 2).fill(0);
    for (const w of wanted) {
      let diagonal = 0;
      for (let j = 1; j <= to - from + 1; j++) {
        const above = row[j];
        row[j] = keys[from + j - 1] === w ? diagonal + 1 : Math.max(row[j], row[j - 1]);
        diagonal = above;
      }
    }
    return row[to - from + 1];
  };
  const slack = Math.max(3, Math.round(n / 4));
  let pick = { score: -1, first: best.at, last: best.at + n - 1 };
  for (let first = Math.max(0, best.at - slack); first <= Math.min(keys.length - 1, best.at + slack); first++) {
    for (let last = first + Math.max(0, n - 1 - slack); last <= Math.min(keys.length - 1, first + n - 1 + slack); last++) {
      const score = lcs(first, last) - 0.01 * (last - first + 1);
      if (score > pick.score) pick = { score, first, last };
    }
  }
  return [words[pick.first].start, words[pick.last].end];
}

export interface Diffed {
  word: string;
  same: boolean;
}

/** Both texts as words, each marked same or different, by the longest run of words they share in order. */
export function diffWords(a: string, b: string): { a: Diffed[]; b: Diffed[] } {
  const A = a.split(/\s+/).filter(Boolean);
  const B = b.split(/\s+/).filter(Boolean);
  const n = A.length;
  const m = B.length;
  const L: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      L[i][j] = key(A[i]) === key(B[j]) ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    }
  }
  const inA = new Array(n).fill(false);
  const inB = new Array(m).fill(false);
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (key(A[i]) === key(B[j])) {
      inA[i] = inB[j] = true;
      i++;
      j++;
    } else if (L[i + 1][j] >= L[i][j + 1]) i++;
    else j++;
  }
  return { a: A.map((word, x) => ({ word, same: inA[x] })), b: B.map((word, x) => ({ word, same: inB[x] })) };
}
