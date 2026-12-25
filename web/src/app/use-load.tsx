import { useCallback, useEffect, useState } from "react";
import { useAccountState } from "../account/use-account";
import type { Answer } from "../api/api";
import { WORDS } from "../copy/words";
import { Button, Notice } from "../ui/controls";
import { OneMoment } from "./Waiting";

interface Loaded<T> {
  data: T | null;
  /** Shown in place of the content until there is some. */
  waiting: React.ReactNode;
  /** Reads it again, for example after it changed elsewhere. */
  again: () => Promise<void>;
}

/** Reads something from the server when the page opens. `read` must not change. */
export function useLoad<T>(read: () => Promise<Answer<T>>): Loaded<T> {
  const [data, setData] = useState<T | null>(null);
  const [failed, setFailed] = useState(false);

  const state = useAccountState();
  const isCovered = state.status === "ready" && state.ended !== undefined;

  const again = useCallback(async () => {
    const answer = await read();
    if (answer.ok) {
      setData(answer.data);
    }
    // With the sign-in ended there is nothing to report: it is read again afterwards.
    setFailed(!answer.ok && answer.why !== "signed_out");
  }, [read]);

  const isMissing = data === null;
  useEffect(() => {
    if (isMissing && !isCovered) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- it sets state only after the answer
      void again();
    }
  }, [again, isMissing, isCovered]);

  const waiting = failed ? (
    <>
      <Notice kind="problem">{WORDS.loadFailed}</Notice>
      <Button
        onClick={() => {
          setFailed(false);
          void again();
        }}
      >
        {WORDS.tryAgain}
      </Button>
    </>
  ) : (
    <OneMoment />
  );
  return { data, waiting, again };
}
