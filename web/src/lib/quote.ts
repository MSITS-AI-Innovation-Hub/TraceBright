// Find quoted words inside section text the way the citation check compares them:
// same letters, any spacing or quote style.

function fold(ch: string): string {
  let c = ch.normalize("NFKC").toLowerCase();
  c = c.replace(/[‘’]/g, "'").replace(/[“”]/g, '"').replace(/[‐-―−]/g, "-");
  return c;
}

/** The [start, end) range of the quote in the original text, or null when it is not there. */
export function findQuote(text: string, quote: string): [number, number] | null {
  let squeezed = "";
  const positions: number[] = [];
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (/\s/.test(ch)) continue;
    const folded = fold(ch);
    for (const part of folded) {
      squeezed += part;
      positions.push(i);
    }
  }
  const needle = Array.from(quote).filter((ch) => !/\s/.test(ch)).map(fold).join("");
  if (!needle) return null;
  const at = squeezed.indexOf(needle);
  if (at < 0) return null;
  return [positions[at], positions[at + needle.length - 1] + 1];
}

const STOP = new Set(["the", "and", "for", "that", "with", "this", "from", "shall", "must", "will", "have", "been", "each", "which", "their", "under", "such", "other", "into", "upon", "than"]);

function keyWords(text: string): string[] {
  return (text.toLowerCase().match(/[a-z][a-z'-]{2,}/g) ?? []).filter((w) => !STOP.has(w));
}

/** When the quote is not in the text: the [start, end) range of the paragraph that shares the most of
 * the quote's words, so staff can compare the two. Null when no paragraph shares at least half. */
export function closestPassage(text: string, quote: string): [number, number] | null {
  const wanted = Array.from(new Set(keyWords(quote)));
  if (wanted.length === 0) return null;
  let best: { score: number; start: number; end: number } | null = null;
  const line = /[^\n]+/g;
  for (let m = line.exec(text); m; m = line.exec(text)) {
    const words = new Set(keyWords(m[0]));
    const score = wanted.filter((w) => words.has(w)).length / wanted.length;
    const length = m[0].length;
    if (!best || score > best.score || (score === best.score && length < best.end - best.start)) {
      best = { score, start: m.index, end: m.index + length };
    }
  }
  if (!best || best.score < 0.5) return null;
  return [best.start, best.end];
}
