# Limitations

This PoC was developed within a limited timeline and controlled environment. It may contain simplified workflows, mock integrations, limited testing coverage, and prototype user interfaces.

It is a proof of concept, not a product. It ran in the Hub's sandbox AWS account from late November 2026, used by the team only, and was never connected to agency systems. The drafts it makes are advisory.

## What was not shown

- **No agency staff used it or judged a draft.** The brief's targets (format judged by staff, citation accuracy against sources, traceability, time saved) were not measured by staff. The evaluation rests on two team-written answer keys, used while tuning (not held out), and on one model reading each draft.
- **No usability test with a person.** A scripted browser test went through five new-user tasks; no one new to the page tried it.
- **The Word file was not opened in Microsoft Word.** It is built and checked by code (one test opens it in LibreOffice when LibreOffice is installed).
- **Not built:** PDF export, OCR, and a view of what changed in a procedure since its last version (left out on purpose).

## What the drafts can get wrong

- "Found word for word" means the quoted words are in the cited section. It does not mean the section governs the step, or that the step is right. A model reader still named about 2.5 citations a draft used beyond their scope, on the 17 procedures tried.
- Conflicts between sources are raised by the writer model, not by code, and were sometimes missed: two of three newer-model drafts of one test request left out the main conflict in the key (which of two state rule sets is in force).
- In the default mode each draft missed one authority the library held, a different one each time (91% to 96% of the key's authorities included).
- Steps can leave choices open (sample sizes, timing) when the sources do not settle them; they are raised as open items for staff.
- Office-wide procedures rest on thin sources, and the training section often has none.

## The library

- It is not included here; it must be rebuilt from official addresses ([data-notes.md](data-notes.md)).
- Refresh is by hand and covers 48 of the 230 public sources; drafts are not re-checked when a source changes.
- Some sources are older editions (three Mississippi Code chapters are the 2013 edition), 32 sources' standing could not be confirmed, licensed standards (IIA) are not held, and there is no OCR: scanned documents cannot be read.
- The agency's internal manuals are not public; the prototype used one synthetic manual.

## Operation and cost

- **Models outside the AWS account.** By default drafts use newer Claude models through OpenRouter, an outside provider, which needs prepaid credit; running out stops drafts at once. In the PoC's deployment the agency's working papers were sent to that provider ([architecture.md](architecture.md)).
- **AWS model limits.** On the Hub's account each Claude model on Bedrock had a daily token limit; a draft that meets it stops.
- **Costs are list-price estimates** per draft, not billed amounts. The deployed account cost about 29 to 30 US dollars a month with no drafting (AWS Cost Explorer, 1 to 27 November 2026), mostly standing charges of the services in [architecture.md](architecture.md).
- No budget alarm was set up.
- The deploy script does not set up a custom domain; the PoC's domain was added by hand.

## Security and governance

- One shared access key for everyone; no user accounts, roles or record of who decided, edited or finalized.
- The API's address is public and the function checks the key itself.
- No security, privacy, accessibility (beyond an automated check) or records-retention review was done. See [security-notes.md](security-notes.md).

## Out of scope

Production deployment; connection to agency systems; automated approval (only a person finalizes); legal interpretation (agency documents and staff edits are agency practice, never law); client records (case examples are synthetic).
