// The 12 sections of the MDRS procedure template, as core/draft.py names them.
export const TEMPLATE = [
  "Title and owner",
  "Purpose and scope",
  "Authority",
  "Roles and responsibilities",
  "Accountability and standards",
  "Review types",
  "Procedure",
  "Escalation",
  "Reporting and feedback",
  "Training and updates",
  "Records",
  "For staff review",
];

/** Built from the other sections, so they are written last. */
export const WRITTEN_LAST = new Set([3, 12]);
