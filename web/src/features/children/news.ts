import { DRAFT, WORDS } from "../../copy/words";

/** News for the page after a save. Kept with the page, so never a nickname. */
export type SavedNews = "saved" | "already_saved" | "saving_on";

export const withNews = (news: SavedNews) => ({ state: { news }, replace: true });

export function newsFrom(state: unknown): string | null {
  const news = typeof state === "object" && state !== null && "news" in state ? state.news : null;
  if (news === "saved") {
    return WORDS.saved;
  }
  if (news === "saving_on") {
    return DRAFT.savingOnAgain;
  }
  return news === "already_saved" ? WORDS.childAlreadySaved : null;
}
