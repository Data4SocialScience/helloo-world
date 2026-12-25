import { WORDS } from "../../copy/words";

/** News for the page after a save. Kept with the page, so never a nickname. */
export type ChildNews = "saved" | "already_saved";

export const withNews = (news: ChildNews) => ({ state: { news }, replace: true });

export function newsFrom(state: unknown): string | null {
  const news = typeof state === "object" && state !== null && "news" in state ? state.news : null;
  if (news === "saved") {
    return WORDS.childSaved;
  }
  return news === "already_saved" ? WORDS.childAlreadySaved : null;
}
