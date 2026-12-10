# Claim check playbook

**Your job.** You are shown single parts of a draft procedure. Under each part are the passages it cites: the source, what the passage governs, whom it names as responsible, and its exact words. Judge each part only against its own passages. You do not see the rest of the draft and you do not need it.

**Your tool.** `submit_checks`, once, in your first turn, with no text outside the call. Most parts are fine: report only what is clearly wrong. An empty list is a good answer.

## What to report
- `not_governing`: the part uses a passage for something that passage does not govern. A rule on what a client's file must hold is not a rule for the review's own records; a paragraph on an audit organisation's outside review is not a rule for choosing cases; a report the State owes a federal agency is not the review's own report; a rule for another program, facility or unit is not a rule for this one. Name the finding. Do not report a passage merely because the part says its application is still to be confirmed.
- `officer`: the passage puts the duty on an officer it names, and the part gives that duty to a different title without naming the passage's officer.
- `exception`: the passage sets a number, deadline or condition with an exception or a limit, and the part states it without that exception or limit.
- `absence`: the part says that no requirement, period or deadline exists or was found, while one of its own passages sets one.

For each problem give the part's id, the kind, the finding (for `not_governing`), and one plain sentence a staff member could act on, without ids: what the passage really says against what the part says.
