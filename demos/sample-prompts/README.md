# Sample prompts

Requests to type on Home. In sample mode any request runs the same made-up draft; with the library and models (see `docs/setup.md`) they make real drafts.

- Draft a procedure for routine vocational rehabilitation case reviews
- Please draft a procedure for our routine case reviews of vocational rehabilitation cases. It should cover how auditors select cases, review them and report findings.
- Draft a procedure for the annual internal audit risk assessment
- Draft a procedure for reviewing how federal grant funds were spent
- Draft a procedure for following up on corrective action after an audit

Notes and an older version can be added with the + button beside the box, for example: "Two reviewers per district. The older version sampled 10 cases a quarter."

In sample mode, the page address can ask for an edge case when a draft starts: `?case=slow`, `?case=fail`, `?case=credit` (the outside provider out of credit), `?case=switch` and others listed in `web/src/api/samples.ts`; `?speed=4` runs a sample draft four times faster.

The two test requests the evaluation scored, and their answer keys, are in `eval/answer_keys.json`.
