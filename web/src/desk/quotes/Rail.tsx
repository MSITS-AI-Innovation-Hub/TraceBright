// The rail: the sections, or what is left to do (the open items in order, "Check first" then "Then", resolved ones
// at the foot), with how many are decided and the way to the next open item.
import type { CSSProperties } from "react";
import type { Draft, Flag } from "../../api/types";
import { Icon } from "../../components/Icon";
import { FLAG_GROUPS } from "../../api/messages";
import { ITEM_NAMES } from "../light/Decide";
import { FLAG_ICONS } from "../Sheet";

interface Props {
  draft: Draft;
  order: Flag[];
  tab: "sections" | "todo";
  onTab: (tab: "sections" | "todo") => void;
  here: number | null;
  openBySection: Map<number, number>;
  /** The open item shown over the quotes column. */
  current: string | null;
  where: (blockId: string | null) => string;
  onSection: (n: number) => void;
  onFlag: (flagId: string, trigger: HTMLElement) => void;
  onNext: () => void;
  onKeys: () => void;
}

const FIRST = new Set(FLAG_GROUPS.filter((g) => g.first).map((g) => g.type));

export function Rail(p: Props) {
  const open = p.order.filter((f) => !f.resolved);
  const decided = p.order.length - open.length;
  const row = (f: Flag) => (
    <li key={f.flag_id}>
      <button
        type="button"
        className={`t-row${f.resolved ? " is-done" : ""}${p.current === f.flag_id ? " is-on" : ""}`}
        aria-current={p.current === f.flag_id || undefined}
        onClick={(e) => p.onFlag(f.flag_id, e.currentTarget)}
      >
        <Icon name={f.resolved ? "check" : FLAG_ICONS[f.type]} />
        <span>
          <b>{ITEM_NAMES[f.type]}</b>
          <span>{p.where(f.block_id)}</span>
          <span className="visually-hidden">{f.resolved ? ", resolved" : ", to decide"}</span>
        </span>
      </button>
    </li>
  );
  const first = open.filter((f) => FIRST.has(f.type));
  const then = open.filter((f) => !FIRST.has(f.type));
  const done = p.order.filter((f) => f.resolved);
  return (
    <>
      <div className="qb-tabs" role="tablist" aria-label="Rail">
        <button type="button" role="tab" id="qb-tab-sections" aria-controls="qb-rail-list" aria-selected={p.tab === "sections"} onClick={() => p.onTab("sections")}>
          Sections
        </button>
        <button type="button" role="tab" id="qb-tab-todo" aria-controls="qb-rail-list" aria-selected={p.tab === "todo"} onClick={() => p.onTab("todo")}>
          To do<span className="n num">{open.length}</span>
        </button>
      </div>
      <div className="qb-rail-list" id="qb-rail-list" role="tabpanel" aria-labelledby={p.tab === "sections" ? "qb-tab-sections" : "qb-tab-todo"}>
        {p.tab === "sections" ? (
          <ol>
            {p.draft.sections.map((s) => {
              const n = p.openBySection.get(s.number) ?? 0;
              return (
                // Named so a section's cell on the finished stage travels to its line here when the report opens.
                <li key={s.number} style={{ viewTransitionName: `sec-${s.number}` } as CSSProperties}>
                  <a
                    className="o-row"
                    href={`#sec-${s.number}`}
                    aria-current={p.here === s.number ? "location" : undefined}
                    onClick={(e) => {
                      e.preventDefault();
                      p.onSection(s.number);
                    }}
                  >
                    <span className="qo-n num">{s.number}</span>
                    <span>{s.title}</span>
                    {n > 0 ? (
                      <span className="qo-c num" aria-label={`${n} open ${n === 1 ? "item" : "items"}`}>
                        <Icon name="flag" />
                        {n}
                      </span>
                    ) : (
                      <span />
                    )}
                  </a>
                </li>
              );
            })}
            <li>
              <a
                className="o-row"
                href="#sec-sources"
                aria-current={p.here === 13 ? "location" : undefined}
                onClick={(e) => {
                  e.preventDefault();
                  p.onSection(13);
                }}
              >
                <span className="qo-n" />
                <span>Sources and quoted words</span>
                <span />
              </a>
            </li>
          </ol>
        ) : p.order.length === 0 ? (
          <p className="t-none">Nothing to decide</p>
        ) : (
          <ul>
            {first.length > 0 && <li className="t-group">Check first</li>}
            {first.map(row)}
            {then.length > 0 && <li className="t-group">Then</li>}
            {then.map(row)}
            {done.length > 0 && <li className="t-group">Resolved</li>}
            {done.map(row)}
          </ul>
        )}
      </div>
      <div className="qb-left" role="status">
        <p className="left-h">
          <span>
            <b className="num">{decided}</b> of {p.order.length} decided
          </span>
          <span className="num">{open.length} open</span>
        </p>
        <div className="segs" aria-hidden="true">
          {p.order.map((f, i) => (
            <i key={f.flag_id} className={i < decided ? "on" : ""} />
          ))}
        </div>
        <p className="left-row">
          <button type="button" className="btn btn-sm" onClick={p.onNext} disabled={open.length === 0}>
            {open.length ? "Next open item" : "All decided"} <kbd aria-hidden="true">N</kbd>
          </button>
          <button type="button" className="btn btn-sm" onClick={p.onKeys} aria-haspopup="dialog">
            Keys <kbd aria-hidden="true">?</kbd>
          </button>
        </p>
      </div>
    </>
  );
}
