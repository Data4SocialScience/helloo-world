import type { SignInNotice } from "../../account/account";
import { PLANNED, WORDS } from "../../copy/words";

/** Our own words for each case. Text from Google or the sign-in service is never shown. */
export const NOTICES: Record<SignInNotice, string> = {
  ended: WORDS.signInEnded,
  use_email_code: PLANNED.useEmailCode,
  sign_in_method_not_allowed: WORDS.methodNotAllowed,
  google_cancelled: PLANNED.googleCancelled,
  others_unknown: WORDS.othersUnknown,
  google_failed: PLANNED.googleFailed,
};
