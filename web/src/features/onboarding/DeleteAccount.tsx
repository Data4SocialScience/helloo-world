import { WORDS } from "../../copy/words";

/** Named and explained, but not offered: T13 builds it (register: delete-account). */
export function DeleteAccount() {
  return (
    <section className="aside" aria-label={WORDS.deleteAccount}>
      <h2>{WORDS.deleteAccount}</h2>
      <p>{WORDS.deleteUnavailable}</p>
    </section>
  );
}
