// Sample mode only: a Word-readable document (HTML saved as .doc) of a draft, in the outline of the real Word file
// (export/word.py, the Clean copy): the status, the title, one line of facts and four numbers; the procedure with
// a number in brackets where a part quotes a source ([8, 27] found word for word, [▲29] needs review, [12†] from an
// older edition, proposed or repealed) and a sign after a part with no authority (⊘), MDRS practice (◆) or a staff edit (✎);
// section 12 as one table; Appendix A, the sources and their numbered passages; Appendix B, the parts without a
// quoted source; and the key in the footer. The passage numbers are the page's and the Word file's (lib/passages).
import type { Block, Citation, Draft, Section } from "../api/types";
import { citationMessage, daggerWords, FLAG_GROUPS, flagWords, friendlyDates, plural, shortDate, statusQualifier, STATUS_NAMES } from "../api/messages";
import { places, stepNumbers } from "./draft";
import { madeLabel } from "./madeWith";
import { missingNumbers } from "./numbers";
import { citationKey, passages, type Passage } from "./passages";
import { siteName } from "./sites";

const ADVISORY = "Advisory draft · not yet finalized";
const NO_AUTHORITY = "No authority identified";
const PRACTICE = "MDRS practice";
const EDITED = "Edited by staff";
const STAFF_NOTE = "Staff note";
// The marks' colours, as tokens.css: found is the one yellow, needs review the red on its light tint.
const FOUND_FILL = "#F8D878";
const REVIEW = "#B3261E";
const REVIEW_TINT = "#F7DDDA";
const INK = "#15213B";
const QUIET = "#586377";
const RULE = "#D5DBE3";

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const isNote = (b: Block) => b.kind === "paragraph" && b.heading === STAFF_NOTE;
const open = (d: Draft) => d.flags.filter((f) => !f.resolved);
const clip = (text: string, limit = 110) => {
  const t = text.split(/\s+/).join(" ");
  if (t.length <= limit) return t;
  const cut = t.slice(0, limit);
  const space = cut.lastIndexOf(" ");
  return `${(space > limit * 0.6 ? cut.slice(0, space) : cut).replace(/[ ,;:]+$/, "")}…`;
};
/** Placeholders the writer left, "[to be set]", as blanks for staff to fill: dotted underline, italic, never a mark's colour. */
const withBlanks = (text: string) => esc(text).replace(/(\[[^\]]*\])/g, `<span style="font-style:italic;color:${QUIET};border-bottom:1px dotted ${QUIET}">$1</span>`);
const found = (inner: string) => `<span style="background:${FOUND_FILL};color:${INK};padding:0 1pt">${inner}</span>`;
const review = (inner: string) => `<span style="background:${REVIEW_TINT};color:${REVIEW};padding:0 1pt;font-weight:bold">${inner}</span>`;
const SIGNS = { none: "&#8856;", practice: "&#9670;", edited: "&#9998;" } as const;

function reason(c: Citation, block: Block): string {
  if (c.reason === "number_not_in_quote") {
    const missing = missingNumbers(block.text, block.citations.map((x) => x.quote));
    if (missing.length) return `The step says “${missing.join(", ")}”, but the quoted source text does not.`;
  }
  return citationMessage(c.reason ?? "quote_not_found");
}

export function wordDocumentHtml(draft: Draft, finalizedOn: string | null, sectionOf: (ref: string) => Section | undefined = () => undefined): string {
  const final = draft.state === "finalized" || finalizedOn !== null;
  const numbers = stepNumbers(draft);
  const where = places(draft);
  const list = passages(draft);
  const byKey = new Map(list.map((p) => [p.key, p]));
  const blocks = draft.sections.flatMap((s) => s.blocks);
  const blockOf = (id: string) => blocks.find((b) => b.block_id === id)!;
  const unconfirmed = (ref: string) => {
    const s = sectionOf(ref);
    return Boolean(s && (s.status !== "in_force" || s.origin === "web_found"));
  };
  // The one mark of a source's status: a dagger after the number when the current law may say something different.
  const dagger = (ref: string) => (daggerWords(sectionOf(ref)?.status) ? "†" : "");
  const passageFound = (p: Passage) => p.uses.every((u) => blockOf(u.blockId).citations[u.index].check === "verified");
  const noSource = (b: Block, n: number) => b.basis === "none_identified" && n !== 1 && n !== 12 && !isNote(b);
  const out: string[] = [];
  const para = (html: string, style = "") => out.push(`<p${style ? ` style="${style}"` : ""}>${html}</p>`);

  // The head: the status, the title, the facts, four numbers.
  const opened = open(draft).length;
  const state = final ? `${finalizedOn ? `Finalized on ${finalizedOn}` : "Finalized"} by staff review` : ADVISORY;
  const detail = final
    ? opened
      ? `${plural(opened, "item was", "items were")} still open.`
      : "Every item for staff review has been resolved."
    : opened
      ? `TraceBright wrote this draft. Staff decide the ${plural(opened, "open item")} in section 12, then finalize it before anyone relies on it.`
      : "TraceBright wrote this draft. Staff read it through and finalize it before anyone relies on it.";
  para(`<b>${esc(state)}.</b> ${esc(detail)}`, `background:#F5F7F9;border-left:3pt solid ${final ? INK : QUIET};padding:4pt 8pt`);
  out.push(`<h1>${esc(draft.title)}</h1>`);
  const facts = [draft.procedure_kind === "new" ? "New procedure" : "Update of an existing procedure", madeLabel(draft, null) || "Models not recorded"];
  if (draft.lessons_applied.length) facts.push(`${plural(draft.lessons_applied.length, "lesson")} from earlier staff edits`);
  facts.push(`File made ${shortDate(new Date().toISOString())}`);
  para(esc(facts.join(" · ")), `color:${QUIET};font-size:9.5pt`);
  const nFound = list.filter(passageFound).length;
  const nNone = draft.sections.flatMap((s) => s.blocks.map((b) => noSource(b, s.number))).filter(Boolean).length;
  const box: [number, string][] = [
    [nFound, `${found("[n]")} quoted ${nFound === 1 ? "passage" : "passages"} found word for word`],
    [list.length - nFound, `${review("[&#9650;n]")} quoted ${list.length - nFound === 1 ? "passage needs" : "passages need"} review`],
    [nNone, `${SIGNS.none} ${nNone === 1 ? "part" : "parts"} with no authority identified`],
    [opened, `${opened === 1 ? "item" : "items"} ${final ? "still open" : "open for staff"}, section 12`],
  ];
  out.push(`<table class="box"><tr>${box.map(([n, words]) => `<td><b style="font-size:16pt">${n}</b><br>${words}</td>`).join("")}</tr></table>`);
  para(list.length ? "A number in brackets after a part points to the words it quotes, in Appendix A. Found means the words are in the source. It does not mean the step is right." : "This draft quotes no sources.", `color:${QUIET};font-size:9.5pt`);

  // The procedure.
  for (const section of draft.sections) {
    out.push(`<h2>${section.number}. ${esc(section.title)}</h2>`);
    for (const block of section.blocks) {
      if (isNote(block)) {
        para(`<b>${STAFF_NOTE}:</b> ${withBlanks(block.text)}`, `border-left:2pt solid ${RULE};padding-left:6pt`);
        continue;
      }
      if (block.heading) out.push(`<h3>${esc(block.heading)}</h3>`);
      const lead = block.kind === "step" ? `<b>${numbers.get(block.block_id)}</b>&nbsp;&nbsp;` : block.kind === "bullet" ? "•&nbsp;" : "";
      const cited = new Map<number, { p: Passage; ok: boolean }>();
      for (const c of block.citations) {
        const p = byKey.get(citationKey(c))!;
        cited.set(p.n, { p, ok: c.check === "verified" && (cited.get(p.n)?.ok ?? true) });
      }
      const sorted = Array.from(cited.values()).sort((a, b) => a.p.n - b.p.n);
      const ok = sorted.filter((x) => x.ok).map((x) => `${x.p.n}${dagger(x.p.sectionRef)}`);
      const miss = sorted.filter((x) => !x.ok).map((x) => review(`[&#9650;${x.p.n}${dagger(x.p.sectionRef)}]`));
      const marks = [noSource(block, section.number) ? SIGNS.none : "", block.basis === "practice_lesson" ? SIGNS.practice : "", block.edited_by_staff ? SIGNS.edited : ""].filter(Boolean);
      para(`${lead}${withBlanks(block.text)}${ok.length ? ` ${found(`[${ok.join(", ")}]`)}` : ""}${miss.length ? ` ${miss.join(" ")}` : ""}${marks.length ? ` ${marks.join(" ")}` : ""}`);
    }
    if (section.number === 12) staffReview(draft, final, where, out);
  }
  if (final) out.push(`<h3>Approval</h3><p style="color:${QUIET}">Staff finalized this procedure in TraceBright. Sign below to adopt it.</p><p style="margin-top:30pt">Reviewed by ______________________ Date ________&nbsp;&nbsp;&nbsp; Approved by ______________________ Date ________</p>`);

  // Appendix A: the sources, each once, with their numbered passages.
  out.push('<h2 style="page-break-before:always">Appendix A. Sources and quoted words</h2>');
  if (!list.length) para("This draft cites no sources.");
  else {
    para("Every passage the procedure quotes, under its source, with the number it carries in the text and the parts that cite it.", `color:${QUIET};font-size:9.5pt`);
    const bySource = new Map<string, Passage[]>();
    for (const p of list) {
      const id = p.sectionRef.split("#")[0];
      bySource.set(id, [...(bySource.get(id) ?? []), p]);
    }
    for (const [id, ps] of bySource) {
      const s = sectionOf(ps[0].sectionRef);
      const name = s ? s.citation.replace(/\s*(§|CRM-|Rule|\d+\.\d+).*$/, "").replace(/,\s*$/, "") || s.citation : id;
      const unc = unconfirmed(ps[0].sectionRef);
      out.push(`<h3>${esc(name)}</h3>`);
      if (s) {
        const from = s.origin === "web_found" ? "Found on the web" : s.status === "synthetic" ? "Made for the prototype" : (siteName(s.url) ?? (s.jurisdiction === "mdrs" ? "MDRS document" : "TraceBright library"));
        para(`${unc ? "<b>" : ""}${esc(STATUS_NAMES[s.status])}.${unc ? "</b>" : ""}${s.status_note ? ` ${esc(s.status_note)}` : ""} ${esc(from)}, retrieved ${esc(shortDate(s.retrieved))}.`, `color:${QUIET};font-size:9.5pt`);
      } else para("This section could not be found in the library, so its quotes were not checked.", `color:${QUIET};font-size:9.5pt`);
      for (const p of ps) {
        const ok = passageFound(p);
        const mark = dagger(p.sectionRef);
        const num = ok ? found(`${p.n}${mark}`) : review(`&#9650;${p.n}${mark}`);
        const sec = sectionOf(p.sectionRef);
        const q = sec ? statusQualifier(sec.status, sec.origin, sec.retrieved, sec.status_note) : "";
        const why = p.uses.filter((u) => blockOf(u.blockId).citations[u.index].check !== "verified").map((u) => reason(blockOf(u.blockId).citations[u.index], blockOf(u.blockId)));
        const uses = Array.from(new Set(p.uses.map((u) => where.get(u.blockId) ?? u.blockId)));
        para(
          `${num}&nbsp; <b>${esc(p.citation.label.replace(/\.$/, ""))}.</b>${q ? ` <i style="color:${QUIET}">${esc(q)}.</i>` : ""}${why.length ? ` <span style="color:${REVIEW}">Needs review: ${esc(Array.from(new Set(why)).join(" "))}</span>` : ""} “${esc(p.citation.quote.split(/\s+/).join(" "))}” <small>${esc(uses.join("; "))}</small>`,
          "font-size:10pt;margin-left:0.3cm",
        );
      }
    }
  }

  // Appendix B: the parts without a quoted source.
  out.push("<h2>Appendix B. Parts without a quoted source</h2>");
  const listed = draft.sections.flatMap((s) => s.blocks.filter((b) => noSource(b, s.number) || b.basis === "practice_lesson" || (b.edited_by_staff && !isNote(b))).map((b) => ({ b, n: s.number })));
  if (!listed.length) para("Every part rests on a quoted source, and staff have edited none.");
  else {
    para("The parts of the procedure that no quoted passage stands behind, and the parts staff changed. They may be right. Staff decide.", `color:${QUIET};font-size:9.5pt`);
    out.push('<table class="grid"><tr><th>Where</th><th>What it says</th><th>What it rests on</th></tr>');
    for (const { b, n } of listed) {
      const rests = [noSource(b, n) ? `${SIGNS.none} ${NO_AUTHORITY}.` : "", b.basis === "practice_lesson" ? `${SIGNS.practice} ${PRACTICE}, from a staff edit${b.lesson_date ? ` on ${esc(shortDate(b.lesson_date))}` : ""}. Practice, not a legal citation.` : "", b.edited_by_staff ? `${SIGNS.edited} ${EDITED}.` : ""].filter(Boolean);
      out.push(`<tr><td><b>${esc(where.get(b.block_id) ?? b.block_id)}</b></td><td>${withBlanks(clip(b.text))}</td><td>${rests.join("<br>")}</td></tr>`);
    }
    out.push("</table>");
  }

  // The footer: the key to the marks, in one line.
  const key = `${found("[n]")} found word for word, Appendix A · ${review("[&#9650;n]")} needs review · † older edition, proposed or repealed: check the current law · ${SIGNS.none} ${NO_AUTHORITY.toLowerCase()} · ${SIGNS.practice} ${PRACTICE} · ${SIGNS.edited} ${EDITED.toLowerCase()}`;
  return `<html><head><meta charset="utf-8"><title>${esc(draft.title)}</title>
<style>body{font-family:Georgia,"Times New Roman",serif;font-size:11pt;color:${INK}}h1,h2,h3,table,small{font-family:"Segoe UI",Arial,sans-serif}h1{font-size:22pt}h2{font-size:14pt;border-bottom:1px solid ${RULE};margin-top:18pt}h3{font-size:11.5pt}table{border-collapse:collapse;width:100%;font-size:9.5pt}table.box td{border:1px solid ${RULE};padding:5pt 7pt;vertical-align:top;width:25%}table.grid th,table.grid td{border:1px solid ${RULE};padding:3pt 5pt;vertical-align:top;text-align:left}table.grid th{background:#E9EDF2}small{color:${QUIET}}</style>
</head><body>${out.join("\n")}<p style="color:${QUIET};font-size:8.5pt;border-top:1px solid ${RULE};margin-top:24pt;font-family:'Segoe UI',Arial,sans-serif">${key}</p></body></html>`;
}

/** Section 12: one table, "Check first", then "Then", then those resolved, with a column for the decision. */
function staffReview(draft: Draft, final: boolean, where: Map<string, string>, out: string[]): void {
  const opened = open(draft);
  const resolved = draft.flags.filter((f) => f.resolved);
  const total = draft.flags.length;
  out.push(
    `<p style="color:${QUIET}">${
      !opened.length
        ? "Nothing is left to decide."
        : `${opened.length} of ${total} ${total === 1 ? "item is" : "items are"} open.${final ? " Staff finalized the draft with these items open." : " Start at the top: the first group decides whether a step can be relied on. Write each decision in the last column, then record it in TraceBright."}`
    }</p>`,
  );
  if (!total) return;
  const first = new Set(FLAG_GROUPS.filter((g) => g.first).map((g) => g.type));
  const order = (t: string) => FLAG_GROUPS.findIndex((g) => g.type === t);
  const named = new Map(FLAG_GROUPS.map((g) => [g.type, g.one[0].toUpperCase() + g.one.slice(1)]));
  const groups: [string, typeof draft.flags][] = [
    ["Check first: these decide whether a step can be relied on", opened.filter((f) => first.has(f.type)).sort((a, b) => order(a.type) - order(b.type))],
    ["Then", opened.filter((f) => !first.has(f.type)).sort((a, b) => order(a.type) - order(b.type))],
    ["Resolved: staff marked these resolved, and their notes are kept as a record", resolved],
  ];
  out.push('<table class="grid"><tr><th>No.</th><th>Where</th><th>What to decide</th><th>Staff decision</th></tr>');
  let n = 0;
  for (const [title, items] of groups) {
    if (!items.length) continue;
    out.push(`<tr><td colspan="4" style="background:#F5F7F9"><b>${esc(title)}</b></td></tr>`);
    for (const f of items) {
      n += 1;
      const place = f.block_id ? (where.get(f.block_id) ?? "Whole draft") : "Whole draft";
      const by = f.raised_by === "code" ? "From the citation check" : "Raised while writing";
      const decision = f.resolved ? (f.resolution_note ? friendlyDates(f.resolution_note) : "Marked resolved, with no note.") : "";
      out.push(`<tr><td>${n}</td><td><b>${esc(place)}</b></td><td><b>${esc(named.get(f.type) ?? "Item")}.</b> ${esc(flagWords(f.text))}<br><small>${by}</small></td><td>${esc(decision)}</td></tr>`);
    }
  }
  out.push("</table>");
}
