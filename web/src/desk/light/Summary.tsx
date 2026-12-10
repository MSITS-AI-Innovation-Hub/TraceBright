// "Before you rely on it": what the draft's marks add up to, each row led by the mark itself, so the
// summary is also the key to the marks. Then where the quotes come from, and how the draft was made.
import type { Draft, RunStatus, SourceStatus } from "../../api/types";
import { FLAG_GROUPS } from "../../api/messages";
import { Icon } from "../../components/Icon";
import { allBlocks, openFlags, trustSummary } from "../../lib/draft";
import { Feed, Notices } from "./Live";
import { Story } from "./Story";
import { Strips, type StripRow } from "./Strips";

const QUALIFIER_WORDS: Partial<Record<SourceStatus, [string, string]>> = {
  synthetic: ["synthetic example", "synthetic examples"],
  old_edition: ["from an older edition", "from older editions"],
  unknown: ["status not confirmed", "status not confirmed"],
  proposed: ["proposed, not in force", "proposed, not in force"],
  repealed: ["repealed", "repealed"],
};

interface Props {
  draft: Draft;
  status: RunStatus;
  /** Each cited section's status, as far as known. */
  statuses: Map<string, { status: SourceStatus } | null>;
  statusKnown: boolean;
  finalized: boolean;
  mapRows: StripRow[];
  mapKey: "live" | "cited";
  onOpenMiss: (() => void) | null;
  onDecide: () => void;
  onFinalize: () => void;
  onOpenRef: (ref: string) => void;
  onOpenSource?: (sourceId: string) => void;
  labelOf: (ref: string) => string;
  /** Where to play the run back, when it has a timeline. */
  replayHref?: string | null;
  /** The run, for the line that leads back to its finished stage. */
  runId?: string;
  /** The draft has just become ready while the page watched. */
  arriving?: boolean;
}

export function Summary({ draft, status, statuses, statusKnown, finalized, mapRows, mapKey, onOpenMiss, onDecide, onFinalize, onOpenRef, onOpenSource, labelOf, replayHref, runId, arriving = false }: Props) {
  const t = trustSummary(draft, statuses);
  const open = openFlags(draft);
  const practice = allBlocks(draft).filter((b) => b.basis === "practice_lesson").length;
  const byStatus = new Map<SourceStatus, number>();
  for (const c of allBlocks(draft).flatMap((b) => b.citations)) {
    const s = statuses.get(c.section_ref);
    if (c.check === "verified" && s && s.status !== "in_force") byStatus.set(s.status, (byStatus.get(s.status) ?? 0) + 1);
  }
  const breakdown = Array.from(byStatus.entries())
    .map(([s, n]) => `${n} ${(QUALIFIER_WORDS[s] ?? [s, s])[n === 1 ? 0 : 1]}`)
    .join(", ");
  const citeOpen = open.filter((f) => f.type === "citation_not_verified").length;
  const first = open.filter((f) => FLAG_GROUPS.find((g) => g.type === f.type)?.first).length;

  return (
    <div className={`summary${arriving ? " is-arriving" : ""}`}>
      <Story status={status} draft={draft} replayHref={replayHref ?? null} runId={runId} />
      <div className="lt-h">
        <h2 id="summary-title">Before you rely on it</h2>
      </div>
      <section className="panel sum" aria-labelledby="summary-title">
        <ul className="sum-l">
          <li>
            <span className="sum-g">
              <span className="tick is-key" aria-hidden="true">
                <Icon name="check" />
              </span>
            </span>
            <span className="sum-x">
              <mark className="lit">
                <b className="num">
                  {t.verified} of {t.citations}
                </b>{" "}
                quotes found word for word
              </mark>{" "}
              in their sources.
              <small>Found means the words are there. It does not mean the step is right.</small>
            </span>
          </li>
          {t.needsReview > 0 && (
            <li>
              <span className="sum-g">
                <span className="tick is-miss is-key" aria-hidden="true">
                  <Icon name="miss" />
                </span>
              </span>
              <span className="sum-x">
                <b className="num">{t.needsReview}</b> {t.needsReview === 1 ? "quote needs" : "quotes need"} review.{" "}
                {citeOpen === 0 ? (finalized ? "Staff decided." : `Staff marked ${t.needsReview === 1 ? "it" : "them"} as reviewed.`) : finalized ? "Left open at finalizing." : `Check ${t.needsReview === 1 ? "it" : "them"} first.`}
                <small>Not found in the cited section, or a number the quote does not hold.</small>
              </span>
              {onOpenMiss && (
                <span className="sum-a">
                  <button type="button" className="btn btn-sm" onClick={onOpenMiss}>
                    Open
                  </button>
                </span>
              )}
            </li>
          )}
          <li>
            <span className="sum-g st-mark" aria-hidden="true">
              <Icon name="old_edition" />
            </span>
            <span className="sum-x">
              {!statusKnown ? (
                <span className="muted">Looking up the status of each source…</span>
              ) : t.notInForce === 0 ? (
                <>Every found quote comes from a source in force.</>
              ) : (
                <>
                  <b className="num">{t.notInForce}</b> found {t.notInForce === 1 ? "quote comes" : "quotes come"} from sources not confirmed in force.
                  <small>{breakdown}. Each is labelled after its citation.</small>
                </>
              )}
            </span>
          </li>
          <li>
            <span className="sum-g tone-none" aria-hidden="true">
              <Icon name="none" />
            </span>
            <span className="sum-x">
              {t.noSource === 0 ? (
                <>Every part rests on a source.</>
              ) : (
                <>
                  <b className="num">{t.noSource}</b> {t.noSource === 1 ? "part rests" : "parts rest"} on no source: <span className="mk mk-none">No authority identified</span>.
                  <small>They may be fine as MDRS practice. Staff decide.</small>
                </>
              )}
            </span>
          </li>
          <li>
            <span className="sum-g tone-practice" aria-hidden="true">
              <Icon name="practice" />
            </span>
            <span className="sum-x">
              {practice === 0 ? (
                <>No part follows MDRS practice from an earlier staff edit.</>
              ) : (
                <>
                  <b className="num">{practice}</b> {practice === 1 ? "part follows" : "parts follow"} <span className="mk mk-practice">MDRS practice</span> from an earlier staff edit. Practice, not law.
                </>
              )}
            </span>
          </li>
          <li>
            <span className="sum-g tone-edited" aria-hidden="true">
              <Icon name="edited" />
            </span>
            <span className="sum-x">
              {t.edited === 0 ? (
                <>No staff edits yet.</>
              ) : (
                <>
                  <b className="num">{t.edited}</b> {t.edited === 1 ? "part" : "parts"} <span className="mk mk-edited">edited by staff</span>. Quotes are checked again on every save.
                </>
              )}
            </span>
          </li>
        </ul>
        <div className="decide-cta">
          {open.length === 0 ? (
            <>
              <p>
                <b>Every item has a decision.</b>
                {finalized ? "" : " Read it through, then finalize."}
              </p>
              {!finalized && (
                <button type="button" className="btn btn-primary" onClick={onFinalize}>
                  Finalize…
                </button>
              )}
            </>
          ) : (
            <>
              <p>
                <b className="num">{open.length}</b> {open.length === 1 ? "item needs" : "items need"} a staff decision
                {first > 0 ? <>, {first} to check first</> : ""}.
              </p>
              {!finalized && (
                <button type="button" className="btn btn-primary" onClick={onDecide}>
                  Decide them one by one
                </button>
              )}
            </>
          )}
        </div>
      </section>
      {mapRows.length > 0 && (
        <>
          <h3 className="sub-lt">
            Where the quotes come from
            <span>Select a lit section to open it</span>
          </h3>
          <Strips rows={mapRows} label="Where the quotes come from" onOpen={onOpenRef} onOpenSource={onOpenSource} labelOf={labelOf} keyFor={mapKey} fold={8} />
        </>
      )}
      <Notices notices={status.notices} title="Worked around during the run" />
      {(status.activity?.length ?? 0) > 0 && <Feed activity={status.activity!} started={status.started} onOpen={onOpenRef} title="What happened during the run" open={false} />}

    </div>
  );
}
