# Handoff

For a team or agency that wants to continue from this proof of concept.

## Where to start

1. Run it as a stranger would: [setup.md](setup.md), steps 1 to 4. The page in sample mode shows the whole workflow in a few minutes.
2. Read [architecture.md](architecture.md) for how a draft is made and what each agent may and may not do, then `agents/pipeline.py`, which runs the stages in order.
3. The data formats every part shares are in `core/draft.py`, `core/runs.py` and `core/sources.py`. The page's view of them is `web/src/api/types.ts`.
4. The rules the agents get are `agents/rules.md` and `agents/playbooks/`; the rules code enforces are in `checks/`.
5. What the PoC learned deploying on a locked-down AWS account is in [`../infra/README.md`](../infra/README.md).

## What would come next

In the order the PoC's own results suggest:

| Step | Why |
|---|---|
| An evaluation with agency staff: about 20 drafts and 100 step-to-citation pairs, against a format checklist | The brief's targets can only be measured by the people who use the procedures |
| A decision with the agency and the Hub on the model provider | By default agency papers go to an outside provider; the AWS route keeps them in the account at a higher cost per draft |
| Individual sign-in, a security and privacy review, a budget alarm | One shared key, no record of who acted, costs are estimates |
| Agree the template, the list of procedures and a glossary with the agency | The template was written by the team |
| Fill the library's gaps and settle which state rule set is in force | The authorities drafts missed trace to these |
| A scheduled refresh that marks the steps a changed source affects | Sources change after a procedure is drafted |
| A time study against drafting by hand | The benefit was not measured |

## Running costs seen in the PoC

From the PoC's measurements (basis in [testing.md](testing.md)): about 0.07 US dollars a draft in the default mode, 0.53 in Expert, 0.85 and 1.50 for the same modes on Amazon Bedrock models, at list prices; and about 29 to 30 US dollars a month for the deployed services with no drafting (AWS Cost Explorer, 1 to 27 November 2026). OpenRouter needs prepaid credit.

## Things to know

- The agency's documents, the library's texts and every saved draft were kept out of this repository. A new deployment starts with an empty data bucket; build and upload the library first ([data-notes.md](data-notes.md)).
- Deploying with `TB_OUTSIDE_MODELS=allowed` sends what drafts read to OpenRouter; add `TB_OUTSIDE_MDRS_DOCS=send` only if the agency has agreed to its papers going there too.
- `agents/ladder.py` keeps an older behaviour (moving a failing draft to another model) behind `TB_HAND_OVER=on`, off by default. `agents/outline.py` is an outline step that was measured and not kept; it is off.
- Code comments sometimes refer to the team's measurement logs (`eval/RESULTS.md`, `eval/SPEED.md`, `eval/SEARCH-RESULTS.md`). Those logs are not in this copy because they name the agency's procedures and saved drafts; their figures are summarized in [testing.md](testing.md).

## Contacts

The team: Abhishek Ray and Abhiyan Poudel. For the agency partnership and the Hub's process, contact the Mississippi AI Innovation Hub at the Mississippi Department of Information Technology Services.
