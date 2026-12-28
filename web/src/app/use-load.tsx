import { useCallback, useEffect, useState } from "react";
import { useAccountState } from "../account/use-account";
import type { Answer } from "../api/api";
import { WORDS } from "../copy/words";
import { Button, Notice } from "../ui/controls";
import { OneMoment } from "./Waiting";

interface Loaded<T> {
  data: T | null;
  /**
   * Still reading. Draw nothing below what is loading until this is false:
   * content that arrives would move it from under the parent's finger.
   */
  isLoading: boolean;
  /** Shown in place of the content until there is some: a moment, or what failed. */
  waiting: React.ReactNode;
  /** Forgets it and reads it again, for example after it changed elsewhere. */
  reload: () => void;
}

/** Reads something from the server when the page opens. `read` must not change. */
export function useLoad<T>(
  read: () => Promise<Answer<T>>,
  failedText: string = WORDS.loadFailed,
): Loaded<T> {
  const [data, setData] = useState<T | null>(null);
  const [failed, setFailed] = useState(false);

  const state = useAccountState();
  const isCovered = state.status === "ready" && state.ended !== undefined;

  const isMissing = data === null && !failed;
  useEffect(() => {
    if (!isMissing || isCovered) {
      return;
    }
    let isWanted = true;
    void read().then((answer) => {
      if (!isWanted) {
        return;
      }
      if (answer.ok) {
        setData(answer.data);
      } else if (answer.why !== "signed_out") {
        // With the sign-in ended there is nothing to report: it is read again afterwards.
        setFailed(true);
      }
    });
    return () => {
      isWanted = false;
    };
  }, [read, isMissing, isCovered]);

  const reload = useCallback(() => {
    setData(null);
    setFailed(false);
  }, []);

  const waiting = failed ? (
    <>
      <Notice kind="problem">{failedText}</Notice>
      <Button onClick={reload}>{WORDS.tryAgain}</Button>
    </>
  ) : (
    <OneMoment />
  );
  return { data, isLoading: isMissing, waiting, reload };
}
