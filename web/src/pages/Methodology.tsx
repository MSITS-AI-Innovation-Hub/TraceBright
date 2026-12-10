// How a request becomes a checked first draft, on one page that reads in two minutes: mostly figures, short
// labels and measured numbers, each with the drafts it rests on. It describes the default setup.
import { useEffect, type ReactNode } from "react";
import { useClient } from "../api/context";
import { StatusTag, Tag } from "../desk/quotes/marks";
import { useCached } from "../lib/cache";
import { keys } from "../lib/reads";
import { libraryFacts, MEASURED, MODE_ROWS } from "./methodology/facts";
import { RunsOnFigure, StepsFigure } from "./methodology/Figures";

const n = (x: number) => x.toLocaleString("en-US");

function Section({ no, title, children, className }: { no: string; title: string; children: ReactNode; className?: string }) {
  const id = `m-${no}`;
  return (
    <section className={`m-sec${className ? ` ${className}` : ""}`} aria-labelledby={id}>
      <header>
        <span className="m-n" aria-hidden="true">
          {no}
        </span>
        <h2 id={id}>{title}</h2>
      </header>
      {children}
    </section>
  );
}

// The marks as the report draws them.
const Found = ({ children = "Found word for word" }: { children?: ReactNode }) => <Tag kind="found">{children}</Tag>;
const Review = () => <Tag kind="review">Needs review</Tag>;

function TimeStrip() {
  return (
    <div className="m-time">
      <span className="m-time-l">Professional, median of 19 drafts</span>
      <div className="m-track" role="img" aria-label="First section on screen at 60 seconds; draft ready at 113 seconds">
        <span className="m-base" />
        <span className="m-run" style={{ width: `${(113 / 120) * 100}%` }} />
        <span className="m-tick" style={{ left: "50%" }} />
        <span className="m-lab" style={{ left: "50%" }}>
          <b>60 s</b> first section on screen
        </span>
        <span className="m-lab is-end" style={{ left: `${(113 / 120) * 100}%` }}>
          <b>113 s</b> draft ready
        </span>
        <span className="m-ax" style={{ left: 0 }}>
          0
        </span>
        <span className="m-ax" style={{ right: 0 }}>
          120 s
        </span>
      </div>
    </div>
  );
}

function LibraryCounts() {
  const client = useClient();
  const library = useCached(client, keys.library, () => client.getLibrary());
  if (library.loading && !library.data) {
    return (
      <div aria-busy="true" aria-label="Loading the library">
        {[0, 1, 2, 3].map((i) => (
          <span key={i} className="skel" />
        ))}
      </div>
    );
  }
  if (!library.data) return <p className="m-note">The library could not be loaded. Open the Source library to try again.</p>;
  const facts = libraryFacts(library.data);
  const most = Math.max(1, ...facts.kinds.map((k) => k.sections));
  return (
    <>
      <div className="m-figs">
        <div>
          <b className="num">{n(facts.sources)}</b>
          <span>sources</span>
        </div>
        <div>
          <b className="num">{n(facts.sections)}</b>
          <span>sections, stored word for word</span>
        </div>
      </div>
      <table className="m-bars">
        <caption className="visually-hidden">The library by kind of source</caption>
        <thead>
          <tr>
            <th scope="col">Kind</th>
            <th scope="col" className="m-s">
              Sources
            </th>
            <th scope="col">Sections</th>
          </tr>
        </thead>
        <tbody>
          {facts.kinds.map((k) => (
            <tr key={k.label}>
              <th scope="row">{k.label}</th>
              <td className="m-s num">{n(k.sources)}</td>
              <td>
                <span className="m-bar">
                  <i style={{ width: `${(k.sections / most) * 78}%` }} aria-hidden="true" />
                  <span className="num">{n(k.sections)}</span>
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="m-lines">
        <span>
          <b>By origin</b> · {facts.origin.map((o) => `${o.label} ${n(o.n)}`).join(" · ")}
        </span>
        <span>
          <b>By status</b> · {facts.status.map((s) => `${s.label} ${n(s.n)}`).join(" · ")}
        </span>
      </p>
    </>
  );
}

function Unconfirmed() {
  const client = useClient();
  const library = useCached(client, keys.library, () => client.getLibrary());
  const count = library.data ? libraryFacts(library.data).unconfirmed : null;
  if (count === 0) return <>Each source shows its status. Check it before relying on it.</>;
  return (
    <>
      {count === null ? "Some sources are" : count === 1 ? "1 source is" : `${n(count)} sources are`} marked status not confirmed. Check them
      before relying on them.
    </>
  );
}

export function Methodology() {
  useEffect(() => {
    document.title = "Methodology · TraceBright";
  }, []);
  return (
    <div className="method">
      <header className="m-top">
        <h1>Methodology</h1>
        <p>How a request becomes a checked first draft.</p>
      </header>

      <Section no="01" title="From request to draft">
        <ul className="m-legend" aria-hidden="true">
          <li>
            <i className="m-sw is-code" />
            Code
          </li>
          <li>
            <i className="m-sw is-model" />
            Model
          </li>
          <li>
            <i className="m-sw is-staff" />
            Staff
          </li>
          <li>
            <svg className="m-sw-found" viewBox="0 0 18 18" aria-hidden="true">
              <circle cx="9" cy="9" r="7.5" fill="var(--found)" stroke="var(--ink)" strokeWidth="1" />
              <path d="M5.6 9.3l2.3 2.3 4.4-5" fill="none" stroke="var(--ink)" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
            Quotes checked word for word
          </li>
        </ul>
        <figure className="m-fig">
          <StepsFigure />
        </figure>
        <TimeStrip />
      </Section>

      <Section no="02" title="Found word for word">
        <div className="m-grid">
          <div className="m-rules">
            <div className="m-rule">
              <h3>
                <Found>Found</Found>The same words, even with different
              </h3>
              <ul>
                <li>capitals, spacing or line breaks</li>
                <li>curly or straight quotes, any dash</li>
                <li>list bullets or a page number in the stored text</li>
              </ul>
            </div>
            <div className="m-rule">
              <h3>
                <Review />
                Any of these
              </h3>
              <ul>
                <li>a word changed, added, dropped or moved</li>
                <li>
                  part of a word: <code>must not</code> is not in <code>must notify</code>
                </li>
                <li>a quote under 20 characters</li>
                <li>a section not read during this draft</li>
                <li>a number in the step that no quote holds</li>
              </ul>
            </div>
            <div className="m-rule">
              <h3>Does not mean</h3>
              <ul>
                <li>the step is right, or the law applies to it</li>
                <li>the source is current: its status is shown beside it</li>
              </ul>
            </div>
          </div>
          <div className="m-ex">
            <div className="m-ex-h">
              <b>34 CFR 361.45(e)</b>
              <span className="muted">stored text</span>
              <StatusTag status="in_force" words="In force" />
            </div>
            <p className="m-ex-text">
              (e) Standards for developing the individualized plan for employment. The individualized plan for employment{" "}
              <mark>must be developed as soon as possible, but not later than 90 days after the date of determination of eligibility</mark>,
              unless the State unit and the eligible individual agree to the extension of that deadline to a specific date by which the
              individualized plan for employment must be completed.
            </p>
            <ol className="m-tries">
              <li>
                <span className="m-q">
                  <span className="m-k">Quote</span>“must be developed as soon as possible, but not later than 90 days after the date of
                  determination of eligibility”
                </span>
                <span className="m-r">
                  <Found />
                </span>
              </li>
              <li>
                <span className="m-q">
                  <span className="m-k">Quote</span>“must be developed <u>within</u> 90 days <u>of</u> eligibility”
                </span>
                <span className="m-r">
                  <Review />
                  <span className="m-why">Quote not in this section</span>
                </span>
              </li>
              <li>
                <span className="m-q">
                  <span className="m-k">Step, citing quote 1</span>The plan was developed within <u>60</u> days of eligibility.
                </span>
                <span className="m-r">
                  <Review />
                  <span className="m-why">Number not in the quote</span>
                </span>
              </li>
              <li>
                <span className="m-q">
                  <span className="m-k">Step, citing quote 1</span>The case is closed within 90 days of eligibility.
                </span>
                <span className="m-r">
                  <Found />
                  <span className="m-why">The quote is there; the step is wrong</span>
                </span>
              </li>
            </ol>
          </div>
        </div>
      </Section>

      <div className="m-split">
        <Section no="03" title="The marks">
          <dl className="m-marks">
            <dt>
              <Found />
            </dt>
            <dd>Quote is in the cited section.</dd>
            <dt>
              <Review />
            </dt>
            <dd>Quote or number not found. Staff decide.</dd>
            <dt>
              <Tag kind="none">No authority identified</Tag>
            </dt>
            <dd>No stored source supports this part.</dd>
            <dt>
              <Tag kind="practice">MDRS practice</Tag>
            </dt>
            <dd>From an earlier staff edit, not law.</dd>
            <dt>
              <Tag kind="edited">Edited by staff</Tag>
            </dt>
            <dd>Staff changed the words. Checked again on save.</dd>
          </dl>
        </Section>
        <Section no="04" title="The library">
          <LibraryCounts />
        </Section>
      </div>

      <div className="m-split">
        <Section no="05" title="Two modes">
          <table className="m-tbl">
            <thead>
              <tr>
                <td />
                <th scope="col">Professional</th>
                <th scope="col">Expert</th>
              </tr>
            </thead>
            <tbody>
              {MODE_ROWS.map((r) => (
                <tr key={r.step}>
                  <th scope="row">{r.step}</th>
                  <td>{r.professional}</td>
                  <td>{r.expert}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Section>
        <Section no="06" title="Measured">
          <table className="m-tbl">
            <thead>
              <tr>
                <td />
                <th scope="col">Professional</th>
                <th scope="col">Expert</th>
              </tr>
            </thead>
            <tbody>
              {MEASURED.map((r) => (
                <tr key={r.label}>
                  <th scope="row">{r.label}</th>
                  {[r.professional, r.expert].map(([figure, drafts], i) => (
                    <td key={i}>
                      {figure}
                      {drafts && <span className="m-sub">{drafts}</span>}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="m-note">Test drafts of 28 Nov 2026. Two Expert drafts are too few to compare the modes.</p>
        </Section>
      </div>

      <Section no="07" title="What it runs on">
        <figure className="m-fig">
          <RunsOnFigure />
          <figcaption className="m-note">The access key is kept in Parameter Store; the models' key in Secrets Manager, readable only by the runtime.</figcaption>
        </figure>
      </Section>

      <Section no="08" title="Limits">
        <ul className="m-limits">
          <li>
            <b>A first draft</b>
            <span>For staff to review, never a final answer. Advisory until staff finalize it.</span>
          </li>
          <li>
            <b>Words, not judgement</b>
            <span>A found quote can be cited for more than it covers. The claim check catches some of this, not all.</span>
          </li>
          <li>
            <b>Stored text only</b>
            <span>Cites the library or an official .gov page saved during the draft; no web search. A known gap becomes an open item.</span>
          </li>
          <li>
            <b>Varies by run</b>
            <span>The same request has included 91 to 96% of its answer key’s laws.</span>
          </li>
          <li>
            <b>Source status</b>
            <span>
              <Unconfirmed />
            </span>
          </li>
          <li>
            <b>Data</b>
            <span>Requests and sources go to the models. Public or synthetic data only.</span>
          </li>
        </ul>
      </Section>
    </div>
  );
}
