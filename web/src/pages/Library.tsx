// What TraceBright holds and cites: the library in figures, every source by origin with a search and two filters, a
// source opened beside the list with its sections and the words of the one chosen, and at the foot the limits. Every
// figure is counted from GET /library, with the function the Methodology page uses. The address names the source and
// the section open (#/library/{source}/{section}), so either can be linked to.
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useClient } from "../api/context";
import { shortDate } from "../api/messages";
import type { Jurisdiction, LibraryGap, SourceStatus } from "../api/types";
import { Icon } from "../components/Icon";
import { MenuButton } from "../components/MenuButton";
import { STATUS_WORDS } from "../desk/light/Strips";
import { useCached } from "../lib/cache";
import { keys } from "../lib/reads";
import { navigate } from "../lib/router";
import { SourcePanel, Standing } from "./library/SourcePanel";
import { choices, filtering, groupsOf, NO_FILTERS, rowsOf, shown, type Filters, type Row } from "./library/model";
import { AddDocument, AddedTag, RemoveAdded } from "./library/Added";
import { libraryFacts, originLabel, type LibraryFacts } from "./methodology/facts";
import "../styles/library.css";

const n = (x: number) => x.toLocaleString("en-US");

/** The library in figures: what it holds, large; how that divides, in two quiet lines beside it. */
function Figures({ facts }: { facts: LibraryFacts }) {
  const cell = (key: string, value: number, label: ReactNode) => (
    <div key={key} className="lb-fc">
      <dt>{label}</dt>
      <dd className="num">{n(value)}</dd>
    </div>
  );
  return (
    <div className="lb-facts" role="group" aria-label="The library in figures">
      <dl className="lb-hero">
        {cell("sources", facts.sources, "Sources")}
        {cell("sections", facts.sections, "Sections")}
      </dl>
      <div className="lb-sub">
        <div className="lb-line">
          <p className="lb-fg-h">By origin</p>
          <dl className="lb-fg-row">{facts.origins.map((o) => cell(o.key, o.sources, o.label))}</dl>
        </div>
        <div className="lb-line">
          <p className="lb-fg-h">By standing</p>
          <dl className="lb-fg-row">
            {facts.standings.map((s) =>
              cell(
                s.status,
                s.n,
                <>
                  <Icon name={s.status} />
                  {STATUS_WORDS[s.status]}
                </>,
              ),
            )}
          </dl>
        </div>
      </div>
    </div>
  );
}

/** A filter as a small menu: All, then each choice with what it would show. */
function FilterMenu<T extends string>({
  name,
  value,
  options,
  any,
  label,
  icon,
  onPick,
}: {
  name: string;
  value: T | null;
  options: { key: T; n: number }[];
  any: number;
  label: (key: T) => string;
  icon?: boolean;
  onPick: (key: T | null) => void;
}) {
  const current = value ? label(value) : "All";
  return (
    <MenuButton
      className={`btn btn-sm lb-filter${value ? " is-set" : ""}`}
      label={`${name}: ${current}`}
      menuLabel={name}
      face={
        <>
          <span className="lb-filter-k">{name}</span>
          <span className="lb-filter-v">{current}</span>
          <Icon name="chevron" className="dd-chev" />
        </>
      }
    >
      {(close) => (
        <>
          {[{ key: null, n: any }, ...options].map((o) => (
            <button
              key={o.key ?? "all"}
              type="button"
              role="menuitemradio"
              className={`dd-i lb-dd-i${o.n === 0 ? " is-none" : ""}`}
              aria-checked={value === o.key}
              onClick={() => {
                onPick(o.key);
                close();
              }}
            >
              <Icon name="check" className="dd-tick" />
              <span className="lb-dd-n">
                {icon && o.key && <Icon name={o.key as SourceStatus} />}
                {o.key ? label(o.key) : "All"}
              </span>
              <span className="lb-dd-c num">{n(o.n)}</span>
            </button>
          ))}
        </>
      )}
    </MenuButton>
  );
}

function SourceRow({ row, open, onOpen }: { row: Row; open: boolean; onOpen: () => void }) {
  const s = row.source;
  const official = s.official && /^https?:/.test(s.url);
  return (
    <tr className={`lb-row${open ? " is-open" : ""}`} onClick={onOpen} data-ahead={`source:${s.source_id}`}>
      <td className="lb-src" title={s.title}>
        <span className="lb-name">{row.name}</span>
        {row.rest && <span className="lb-rest">{row.rest}</span>}
        <span className="lb-tip" aria-hidden="true">
          {s.title}
        </span>
      </td>
      <td>
        <Standing status={s.status} />
      </td>
      <td className="lb-n num">{n(s.section_count)}</td>
      <td className="lb-when num">
        <span>{shortDate(s.retrieved)}</span>
      </td>
      <td className="lb-link">
        {s.added && <AddedTag />}
        {official && (
          <a href={s.url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()}>
            Official page
            <Icon name="external" />
            <span className="visually-hidden"> of {s.title} (opens in a new tab)</span>
          </a>
        )}
      </td>
      <td className="lb-act">
        <button
          type="button"
          className="btn btn-sm"
          data-source={s.source_id}
          aria-label={`Open ${s.title}`}
          aria-expanded={open}
          onClick={(e) => {
            e.stopPropagation();
            onOpen();
          }}
        >
          Open
        </button>
      </td>
    </tr>
  );
}

/** What the library does not hold, then the limits every source shares: short lines, aligned. */
function Limits({ gaps, held }: { gaps: LibraryGap[]; held: SourceStatus[] }) {
  const unsure = held.filter((s) => s !== "in_force" && s !== "synthetic");
  return (
    <section className="lb-limits" aria-labelledby="lb-limits-h">
      <h2 id="lb-limits-h">Limits</h2>
      {gaps.length > 0 && (
        <>
          <h3>Not held</h3>
          <dl className="lb-lines">
            {gaps.map((g) => (
              <div key={g.topic}>
                <dt>{g.topic}</dt>
                <dd>{g.text}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
      <h3>Every source</h3>
      <dl className="lb-lines">
        {unsure.length > 0 && (
          <div>
            <dt className="lb-tags">
              {unsure.map((s) => (
                <Standing key={s} status={s} />
              ))}
            </dt>
            <dd>May not be the current law.</dd>
          </div>
        )}
        {held.includes("synthetic") && (
          <div>
            <dt className="lb-tags">
              <Standing status="synthetic" />
            </dt>
            <dd>Made up for the prototype.</dd>
          </div>
        )}
        <div>
          <dt>Before relying on a citation</dt>
          <dd>Staff confirm the current wording.</dd>
        </div>
      </dl>
    </section>
  );
}

function Loading() {
  return (
    <div className="lb-loading" aria-busy="true" aria-label="Loading the library">
      <div className="lb-facts is-placeholder">
        <span className="skel" />
        <span className="skel" />
        <span className="skel" />
      </div>
      {[0, 1, 2, 3, 4, 5].map((i) => (
        <span key={i} className="skel lb-skel-row" />
      ))}
    </div>
  );
}

export function Library({ source = null, section = null }: { source?: string | null; section?: string | null }) {
  const client = useClient();
  const library = useCached(client, keys.library, () => client.getLibrary());
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [folded, setFolded] = useState<ReadonlySet<string>>(new Set());
  const openId = source;
  const setOpenId = (id: string) => navigate({ page: "library", source: id });
  const list = useRef<HTMLTableElement>(null);
  const tools = useRef<HTMLDivElement>(null);
  useEffect(() => {
    document.title = "Source library · TraceBright";
  }, []);

  const facts = useMemo(() => (library.data ? libraryFacts(library.data) : null), [library.data]);
  const rows = useMemo(() => (library.data ? rowsOf(library.data) : []), [library.data]);
  const visible = useMemo(() => shown(rows, filters), [rows, filters]);
  const groups = useMemo(() => groupsOf(visible), [visible]);
  const counts = useMemo(() => choices(rows, filters), [rows, filters]);
  const narrowed = filtering(filters);
  const open = openId ? (rows.find((r) => r.source.source_id === openId) ?? null) : null;
  const set = (change: Partial<Filters>) => setFilters((f) => ({ ...f, ...change }));

  // A new search or filter starts the list just under the search, never part way down a list that has shrunk.
  const first = useRef(true);
  useLayoutEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    const table = list.current;
    const bar = tools.current;
    if (!table || !bar) return;
    const top = table.getBoundingClientRect().top + window.scrollY - bar.offsetHeight;
    if (window.scrollY > top) window.scrollTo(0, top);
  }, [filters]);

  const close = () => {
    const id = openId;
    navigate({ page: "library" });
    if (id) document.querySelector<HTMLElement>(`[data-source="${CSS.escape(id)}"]`)?.focus();
  };

  return (
    <div className="library">
      <div className="lb-head">
        <h1>Source library</h1>
        {library.data?.can_add && (
          <AddDocument
            onAdded={(added) => {
              setOpenId(added.source_id);
              // Its row in the list, behind the panel.
              requestAnimationFrame(() => document.querySelector(`[data-source="${CSS.escape(added.source_id)}"]`)?.closest("tr")?.scrollIntoView({ block: "center" }));
            }}
          />
        )}
      </div>
      {library.loading && !library.data ? (
        <Loading />
      ) : library.error && !library.data ? (
        <p className="lb-empty">
          The library could not be loaded. {library.error.message}{" "}
          <button type="button" className="link-btn" onClick={library.reload}>
            Try again
          </button>
        </p>
      ) : (
        facts && (
          <>
            <Figures facts={facts} />
            <section aria-labelledby="lb-sources-h">
              <h2 id="lb-sources-h" className="visually-hidden">
                Sources
              </h2>
              <div className="lb-tools" role="search" ref={tools}>
                <label className="lb-search">
                  <Icon name="find" />
                  <input
                    type="search"
                    placeholder="Name, citation or id"
                    aria-label="Find a source"
                    autoComplete="off"
                    spellCheck={false}
                    value={filters.query}
                    onChange={(e) => set({ query: e.target.value })}
                  />
                </label>
                <FilterMenu<Jurisdiction>
                  name="Origin"
                  value={filters.origin}
                  options={facts.origins.map((o) => ({ key: o.key, n: counts.origin.get(o.key) ?? 0 }))}
                  any={counts.anyOrigin}
                  label={originLabel}
                  onPick={(origin) => set({ origin })}
                />
                <FilterMenu<SourceStatus>
                  name="Standing"
                  value={filters.standing}
                  options={facts.standings.map((s) => ({ key: s.status, n: counts.standing.get(s.status) ?? 0 }))}
                  any={counts.anyStanding}
                  label={(s) => STATUS_WORDS[s]}
                  icon
                  onPick={(standing) => set({ standing })}
                />
                <span className="lb-count num" role="status">
                  {narrowed && `${n(visible.length)} of ${n(rows.length)}`}
                </span>
                <button type="button" className="btn btn-sm btn-quiet lb-clear" hidden={!narrowed} onClick={() => setFilters(NO_FILTERS)}>
                  Clear
                </button>
              </div>
              {visible.length === 0 ? (
                <p className="lb-empty">No source matches. Try fewer words, or clear the filters.</p>
              ) : (
                <table className="lb-table" ref={list}>
                  <caption className="visually-hidden">Sources by origin</caption>
                  <colgroup>
                    <col />
                    <col className="lb-c-st" />
                    <col className="lb-c-n" />
                    <col className="lb-c-when" />
                    <col className="lb-c-link" />
                    <col className="lb-c-act" />
                  </colgroup>
                  <thead>
                    <tr>
                      <th scope="col">Source</th>
                      <th scope="col">Standing</th>
                      <th scope="col" className="lb-n">
                        Sections
                      </th>
                      <th scope="col" className="lb-when">
                        <span>Retrieved</span>
                      </th>
                      <th scope="col">
                        <span className="visually-hidden">Official page</span>
                      </th>
                      <th scope="col">
                        <span className="visually-hidden">Open</span>
                      </th>
                    </tr>
                  </thead>
                  {groups.map((g) => {
                    const shut = folded.has(g.key);
                    return (
                      <tbody key={g.key} className="lb-group">
                        <tr className="lb-gh">
                          <th scope="colgroup" colSpan={6}>
                            <button
                              type="button"
                              aria-expanded={!shut}
                              onClick={() =>
                                setFolded((f) => {
                                  const next = new Set(f);
                                  if (shut) next.delete(g.key);
                                  else next.add(g.key);
                                  return next;
                                })
                              }
                            >
                              <Icon name="chevron" />
                              {g.label}
                              {(narrowed || shut) && <span className="lb-gh-n num">{n(g.rows.length)}</span>}
                            </button>
                          </th>
                        </tr>
                        {!shut &&
                          g.rows.map((r) => (
                            <SourceRow key={r.source.source_id} row={r} open={openId === r.source.source_id} onOpen={() => setOpenId(r.source.source_id)} />
                          ))}
                      </tbody>
                    );
                  })}
                </table>
              )}
            </section>
            <Limits gaps={library.data!.gaps} held={facts.standings.map((s) => s.status)} />
          </>
        )
      )}
      {open && (
        <SourcePanel
          key={open.source.source_id}
          row={open}
          section={section}
          onClose={close}
          remove={
            open.source.added && library.data?.can_add ? (
              <RemoveAdded
                source={open.source}
                onRemoved={() => {
                  navigate({ page: "library" });
                  document.querySelector<HTMLElement>(".lb-add")?.focus();
                }}
              />
            ) : null
          }
        />
      )}
    </div>
  );
}
