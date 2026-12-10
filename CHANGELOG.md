# Changelog

## 0.1.0: the proof of concept (December 2026)

The state of TraceBright at the close of the AI Innovation Hub proof of concept, December 2026.

- Drafts an audit procedure in a 12-section template from one sentence or from a list of procedures, in two modes (Professional, the default, and Expert).
- Code searches the library, a lead agent plans, researchers quote sources in parallel, six writers write; code checks every quote word for word, every number and every named authority, then a last pass edits and checks again.
- The page: Home, Procedures (with each procedure's current version, history, archiving and withdrawing), Drafts, Source library (with documents staff add), Lessons, Methodology, Settings; the run screen; the report with the quotes beside each part; Word download.
- Staff decide open items, edit (each edit checked again) and finalize; finalized edits become lessons for later drafts of the same procedure, labelled agency practice.
- Models: newer Claude models through OpenRouter by default, or Claude models on Amazon Bedrock with a switch in Settings; one retry on the same model, then a plain stop.
- Deployment to AWS (Amplify Hosting, Lambda, Bedrock AgentCore Runtime, S3, a Bedrock Knowledge Base) with deploy and teardown scripts.

### How this public copy differs from the team's working repository

It was made fresh, without the working repository's history. Left out: the library's texts, the agency's documents and list of procedures, saved drafts and lessons, measurement logs and internal review notes. A few files were changed so that no agency text is published: the procedure and gap lists are short samples, two sentences of the sample draft and of one test were reworded, the titles of the agency's papers were taken out of the parser and the test listing, and tests that need the library are skipped without it ([docs/testing.md](docs/testing.md)).
