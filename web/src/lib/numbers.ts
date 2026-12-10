// The numbers a reader takes as claims, a simpler copy of the backend's rule (checks/citation_check.py):
// placeholders, citation numbers ("§ 361.41", "Part 21", "CRM-2.1") and step numbers are left out.

const PLACEHOLDER = /\[[^\]]*\]/g;
const CITATION = /(?:\b\d+\s+(?:CFR|U\.S\.C\.)\s+|§+\s*|\b(?:CFR|U\.S\.C\.|Part|Parts|Title|Rule|Chapter|Section|DI|SI|Standard|Standards)\s+)[\d.\-–()a-z]+/gi;
const CODES = /\b[A-Z]{2,}[-–]\d+(?:\.\d+)*\b|\b\d+(?:\.\d+){1,}\b/g;
const DIGITS = /\d+(?:,\d{3})*(?:\.\d+)?/g;

export function numbersIn(text: string): string[] {
  const plain = text.replace(PLACEHOLDER, " ").replace(CITATION, " ").replace(CODES, " ");
  return (plain.match(DIGITS) ?? []).map((n) => n.replace(/,/g, ""));
}

/** Numbers in the step's text that none of the quotes contains. */
export function missingNumbers(text: string, quotes: string[]): string[] {
  const inQuotes = new Set(quotes.flatMap(numbersIn));
  return Array.from(new Set(numbersIn(text).filter((n) => !inQuotes.has(n))));
}
