import { createContext, useContext, useSyncExternalStore } from "react";
import type { Account, AccountState } from "./account";

export const AccountContext = createContext<Account | null>(null);

export function useAccount(): Account {
  const account = useContext(AccountContext);
  if (account === null) {
    throw new Error("The page is outside the app");
  }
  return account;
}

export function useAccountState(): AccountState {
  const account = useAccount();
  return useSyncExternalStore(account.subscribe, account.getState);
}

/** The signed-in parent, on pages that only they can open. */
export function useParent() {
  const account = useAccount();
  const state = useAccountState();
  if (state.status !== "ready") {
    throw new Error("The page needs a signed-in parent");
  }
  return { ...state, account };
}
