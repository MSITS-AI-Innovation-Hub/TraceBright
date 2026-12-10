// A source opened from the Library: over the right of the list, which never moves. Its name, its title, where it
// stands and why, where it came from, and its sections in their own order (GET /library/{source}), with a search when
// there are many. Choosing a section lays its stored words beside the sections, to their left, so the list stays where
// it is. Escape closes the section, then the source, and puts the focus back where it was.
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useClient } from "../../api/context";
import { shortDate } from "../../api/messages";
import type { Section, SourceStatus } from "../../api/types";
import { Icon } from "../../components/Icon";
import { STATUS_WORDS } from "../../desk/light/Strips";
import { href, navigate } from "../../lib/router";
import { useCached } from "../../lib/cache";
import { keys as reads } from "../../lib/reads";
import { siteName } from "../../lib/sites";
import { originLabel } from "../methodology/facts";
import { AddedTag } from "./Added";
import { kindWord, type Row } from "./model";

/** A source's standing as a filled tag: its shape and its words. */
export function Standing({ status }: { status: SourceStatus }) {
  return (
    <span className={`tag lb-st st-${status}`}>
      <Icon name={status} />
      {STATUS_WORDS[status]}
    </span>
  );
}

/** Where the source came from, in a few words. */
function origin(row: Row): string {
  const s = row.source;
  if (s.status === "synthetic") return "Made for the prototype";
  if (!/^https?:/.test(s.url)) return s.jurisdiction === "mdrs" ? "MDRS document, not public" : "Not public";
  const site = siteName(s.url) ?? "";
  return s.official ? site : `${site}, not an official site`;
}

/** More sections than this, and the list has a search. */
export const SEARCH_FROM = 12;

/** Every word typed is in the section's number or heading. */
export function sectionMatches(item: { label: string; heading: string }, query: string): boolean {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const text = `${item.label} ${item.heading}`.toLowerCase();
  return words.every((w) => text.includes(w));
}

/** The words of the section chosen, beside the list. */
function Reader({ sourceId, sectionId, onClose }: { sourceId: string; sectionId: string; onClose: () => void }) {
  const client = useClient();
  const ref = `${sourceId}#${sectionId}`;
  const asked = useCached(client, reads.section(ref), () => client.getSection(ref));
  // undefined while it comes, null when it is not there (with the server's words why)
  const section: Section | null | undefined = asked.data ?? (asked.error ? null : undefined);
  const why = asked.error?.message ?? null;
  const text = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (text.current) text.current.scrollTop = 0;
  }, [sectionId]);
  const page = section && section.status !== "synthetic" && /^https?:/.test(section.url);
  return (
    <section className="lb-read" aria-labelledby="lb-read-h" aria-busy={section === undefined || undefined}>
      <div className="lb-read-top">
        <h3 id="lb-read-h">{section?.citation ?? sectionId}</h3>
        <button type="button" className="btn btn-sm btn-icon" aria-label="Close the section" title="Close the section (Esc)" onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>
      <div className="lb-read-body" ref={text}>
        {section === undefined ? (
          <div className="lb-read-loading" aria-label="Loading the section">
            {[92, 100, 96, 88, 100, 70, 94, 84].map((w, i) => (
              <span key={i} className="skel" style={{ width: `${w}%` }} />
            ))}
          </div>
        ) : section === null ? (
          <p className="lb-read-none">{why ?? "This section is not in the TraceBright library."}</p>
        ) : (
          <>
            {section.heading && <p className="lb-read-h2">{section.heading}</p>}
            <p className="lb-read-meta">
              Stored word for word, retrieved {shortDate(section.retrieved)}
              {page && (
                <a className="lb-plink" href={section.url} target="_blank" rel="noreferrer">
                  {section.status === "in_force" ? "Official page" : "Source page"}
                  <Icon name="external" />
                  <span className="visually-hidden"> (opens in a new tab)</span>
                </a>
              )}
            </p>
            <div className="lb-read-text" tabIndex={0} aria-label={`${section.citation}, the stored words`}>
              {section.text.split(/\n+/).map((para, i) => (
                <p key={i}>{para}</p>
              ))}
            </div>
          </>
        )}
      </div>
    </section>
  );
}

/** `remove` is what a document staff added offers: Remove, asked once. */
export function SourcePanel({ row, section = null, onClose, remove = null }: { row: Row; section?: string | null; onClose: () => void; remove?: ReactNode }) {
  const s = row.source;
  const client = useClient();
  const box = useRef<HTMLElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const page = /^https?:/.test(s.url) && s.status !== "synthetic";
  const list = useCached(client, reads.source(s.source_id), () => client.getLibrarySource(s.source_id));
  const [query, setQuery] = useState("");
  const sections = list.data?.sections ?? [];
  const searchable = sections.length > SEARCH_FROM;
  const shown = useMemo(() => (query.trim() ? sections.filter((x) => sectionMatches(x, query)) : sections), [sections, query]);
  const chosen = section ? (sections.find((x) => x.section_id === section) ?? null) : null;

  // Over the list from the top of the window, or under the notice that the server cannot be reached.
  useLayoutEffect(() => {
    const place = () => {
      const notice = document.querySelector(".connection-bar");
      box.current?.style.setProperty("--lb-top", `${Math.max(0, notice?.getBoundingClientRect().bottom ?? 0)}px`);
    };
    place();
    window.addEventListener("scroll", place, { passive: true });
    window.addEventListener("resize", place);
    return () => {
      window.removeEventListener("scroll", place);
      window.removeEventListener("resize", place);
    };
  }, []);

  // Opened from its address on a section, the list shows that section; choosing one later moves nothing.
  const shownOnce = useRef(false);
  useLayoutEffect(() => {
    if (shownOnce.current || !section || !list.data) return;
    shownOnce.current = true;
    const col = box.current?.querySelector<HTMLElement>(".lb-col");
    const item = box.current?.querySelector<HTMLElement>(`[data-section="${CSS.escape(section)}"]`);
    if (!col || !item) return;
    // Its own column only: the page's list behind it never scrolls.
    const at = item.getBoundingClientRect().top - col.getBoundingClientRect().top + col.scrollTop;
    if (at > col.clientHeight - 80) col.scrollTop = at - col.clientHeight / 2;
  }, [section, list.data]);

  // The section open as far as the keys know: closed at once, before the address has been followed.
  const sectionOpen = useRef(section);
  sectionOpen.current = section;
  const closeSection = () => {
    const id = section;
    sectionOpen.current = null;
    navigate({ page: "library", source: s.source_id });
    if (id) requestAnimationFrame(() => box.current?.querySelector<HTMLElement>(`[data-section="${CSS.escape(id)}"]`)?.focus());
  };
  const keys = useRef({ onClose, closeSection });
  keys.current = { onClose, closeSection };
  useEffect(() => {
    heading.current?.focus();
    const press = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      e.preventDefault();
      if (sectionOpen.current) keys.current.closeSection();
      else keys.current.onClose();
    };
    document.addEventListener("keydown", press);
    return () => document.removeEventListener("keydown", press);
  }, []);

  return (
    <section className={`lb-panel${section ? " has-section" : ""}`} ref={box} aria-labelledby="lb-panel-h">
      {section && <Reader key={section} sourceId={s.source_id} sectionId={section} onClose={closeSection} />}
      <div className="lb-col">
        <div className="lb-ph">
          <h2 id="lb-panel-h" ref={heading} tabIndex={-1}>
            {row.name}
          </h2>
          <button type="button" className="btn btn-sm btn-icon" aria-label="Close" title="Close (Esc)" onClick={onClose}>
            <Icon name="close" />
          </button>
        </div>
        <div className="lb-pb">
          <p className="lb-ptitle">{s.title}</p>
          <dl className="lb-pfacts">
            <dt>Standing</dt>
            <dd>
              <Standing status={s.status} />
              {s.status_note && <span className="lb-note">{s.status_note}</span>}
            </dd>
            <dt>Origin</dt>
            <dd>
              {originLabel(s.jurisdiction)} · {kindWord(s.kind)}
            </dd>
            <dt>Retrieved</dt>
            <dd>{shortDate(s.retrieved)}</dd>
            <dt>From</dt>
            <dd>
              {s.added ? (
                <span className="lb-from-added">
                  <AddedTag /> {s.added.file_name}
                </span>
              ) : (
                origin(row)
              )}
              {page && (
                <a className="lb-plink" href={s.url} target="_blank" rel="noreferrer">
                  {s.official ? "Official page" : "Source page"}
                  <Icon name="external" />
                  <span className="visually-hidden"> (opens in a new tab)</span>
                </a>
              )}
            </dd>
          </dl>
          {remove}
          <section className="lb-psecs" aria-labelledby="lb-psecs-h">
            <h3 id="lb-psecs-h">
              Sections <span className="num">{s.section_count.toLocaleString("en-US")}</span>
            </h3>
            {searchable && (
              <label className="lb-search lb-sec-search">
                <Icon name="find" />
                <input
                  type="search"
                  placeholder="Number or words"
                  aria-label={`Find a section of ${row.name}`}
                  autoComplete="off"
                  spellCheck={false}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </label>
            )}
            {list.loading && !list.data ? (
              <div className="lb-sec-loading" aria-busy="true" aria-label="Loading the sections">
                {[0, 1, 2, 3, 4].map((i) => (
                  <span key={i} className="skel" />
                ))}
              </div>
            ) : list.error && !list.data ? (
              <p className="lb-more">
                The sections could not be loaded. {list.error.message}{" "}
                <button type="button" className="link-btn" onClick={list.reload}>
                  Try again
                </button>
              </p>
            ) : shown.length === 0 ? (
              <p className="lb-more">{sections.length ? "No section matches. Try fewer words." : "No sections are stored for this source."}</p>
            ) : (
              <ol className="lb-secs">
                {shown.map((x) => {
                  const same = !x.heading || x.heading.trim().toLowerCase() === x.label.trim().toLowerCase();
                  return (
                    <li key={x.section_id}>
                      <a
                        className="lb-sec"
                        data-section={x.section_id}
                        href={href({ page: "library", source: s.source_id, section: x.section_id })}
                        aria-current={chosen?.section_id === x.section_id ? "true" : undefined}
                      >
                        <span className="lb-sec-n num">{x.label}</span>
                        {!same && (
                          <>
                            {" "}
                            <span className="lb-sec-h">{x.heading}</span>
                          </>
                        )}
                      </a>
                    </li>
                  );
                })}
              </ol>
            )}
          </section>
        </div>
      </div>
    </section>
  );
}
