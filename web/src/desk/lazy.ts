// The report (deciding, finalizing, the sources) is the largest part of the page. It loads on its own, fetched
// ahead when the page is idle or a draft is being made, so the first screen paints sooner and a finished draft
// still opens at once. Two reports: quotes beside (the default) and the classic one, chosen in Settings.
import { classicView } from "../lib/reportView";

type Desk = typeof import("./ReviewDesk").ReviewDesk;
type ReviewModule = { default: Desk };
let review: Promise<ReviewModule> | null = null;
let quotes: Promise<ReviewModule> | null = null;
let loadedReview: ReviewModule | null = null;
let loadedQuotes: ReviewModule | null = null;

function loadClassic(): Promise<ReviewModule> {
  review ??= import("./ReviewDesk").then((m) => (loadedReview = { default: m.ReviewDesk }));
  return review;
}

function loadQuotes(): Promise<ReviewModule> {
  quotes ??= import("./quotes/QuotesDesk").then((m) => (loadedQuotes = { default: m.QuotesDesk as Desk }));
  return quotes;
}

/** The report chosen on this computer. */
export function loadReviewDesk(): Promise<ReviewModule> {
  return classicView() ? loadClassic() : loadQuotes();
}

/** For React.lazy: once loaded, answered at once, so the report can open inside a view transition without
 * waiting a turn. */
const now = (loaded: ReviewModule | null, load: () => Promise<ReviewModule>) => (): Promise<ReviewModule> => {
  if (loaded) {
    const m = loaded;
    return { then: (done: (x: ReviewModule) => unknown) => Promise.resolve(done(m)) } as unknown as Promise<ReviewModule>;
  }
  return load();
};
export const classicDeskNow = () => now(loadedReview, loadClassic)();
export const quotesDeskNow = () => now(loadedQuotes, loadQuotes)();
