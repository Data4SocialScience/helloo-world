// Talk: the parent types, and reads help or one answer. What is shown and sent
// is decided in thread.ts; this only draws it. Urgent help is one press away in
// every state.
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Link } from "react-router";
import { useParent } from "../../account/use-account";
import type { Child } from "../../api/api";
import { Page } from "../../app/Page";
import { PAUSED } from "../../app/places";
import { useLoad } from "../../app/use-load";
import { OneMoment } from "../../app/Waiting";
import { reviewedLine } from "../../copy/register";
import { DRAFT, WORDS } from "../../copy/words";
import { Notice } from "../../ui/controls";
import { Composer } from "./Composer";
import { Exchange } from "./Exchange";
import { talkFor, type Talk, type TalkState } from "./store";
import { folded, type Item } from "./thread";
import "./talk.css";

export function TalkPage() {
  const { api, session, account } = useParent();
  const talk = talkFor(api, session.account_ref ?? "");
  const state = useSyncExternalStore(talk.subscribe, talk.getState);
  const { data: children } = useLoad(api.listChildren);
  const announcement = useArrivals(state.items);
  useScreenPresence(talk);

  // With saving off Talk stops, but nothing leaves the screen while help is on
  // it or a message is still on its way, which may bring help.
  const keep = state.items.some(
    (item) => item.phase === "sending" || item.reply?.kind === "safety",
  );
  useEffect(() => {
    if (state.paused && !keep) {
      void account.recheck();
    }
  }, [state.paused, keep, account]);

  return (
    <Page title={WORDS.talkTitle}>
      {state.history === "failed" && <Notice kind="problem">{DRAFT.historyFailed}</Notice>}
      {children?.length === 0 && (
        <p className="notice news">
          {DRAFT.addChildForGuidance}. <Link to="/children/new">{WORDS.addChildTitle}</Link>
        </p>
      )}
      {state.items.length === 0 &&
        (state.history === "loading" ? <OneMoment /> : <p className="lead">{DRAFT.onYourMind}</p>)}
      <Thread talk={talk} state={state} children={children ?? []} />
      <p className="visually-hidden" role="status">
        {announcement === "answer" ? WORDS.answerArrived : ""}
      </p>
      <p className="visually-hidden" role="alert">
        {announcement === "help" ? WORDS.helpArrived : ""}
      </p>
      <div className="talk-foot">
        <details className="urgent">
          <summary>{WORDS.urgentHelp}</summary>
          <p className="reviewed">{reviewedLine("URGENT_HELP_CARD")}</p>
        </details>
        {state.paused ? (
          <>
            <p>{WORDS.talkStopped}</p>
            <Link className="button other" to={PAUSED}>
              {WORDS.seeWhy}
            </Link>
          </>
        ) : (
          <Composer talk={talk} state={state} children={children ?? []} />
        )}
      </div>
    </Page>
  );
}

/** Exchanges in order, with those read before folded together into one line. */
function Thread({ talk, state, children }: { talk: Talk; state: TalkState; children: Child[] }) {
  const runs: { earlier: boolean; items: Item[] }[] = [];
  for (const item of state.items) {
    const earlier = folded(state, item) === "earlier";
    const last = runs.at(-1);
    if (last?.earlier === earlier) {
      last.items.push(item);
    } else {
      runs.push({ earlier, items: [item] });
    }
  }
  const exchange = (item: Item) => (
    <Exchange
      key={item.id}
      item={item}
      fold={folded(state, item)}
      paused={state.paused}
      talk={talk}
      children={children}
    />
  );
  return (
    <div className="thread">
      {runs.map(({ earlier, items }) =>
        earlier ? (
          <details key={items[0]?.id} className="folded">
            <summary>{DRAFT.earlierConversation}</summary>
            {items.map(exchange)}
          </details>
        ) : (
          items.map(exchange)
        ),
      )}
    </div>
  );
}

/** The screen is put away, brought back, or back in reach of the server. */
function useScreenPresence(talk: Talk) {
  useEffect(() => {
    const changed = () => {
      if (document.visibilityState === "hidden") {
        talk.hidden();
      } else {
        talk.shown();
      }
    };
    const online = () => {
      talk.online();
    };
    talk.shown();
    document.addEventListener("visibilitychange", changed);
    window.addEventListener("online", online);
    return () => {
      document.removeEventListener("visibilitychange", changed);
      window.removeEventListener("online", online);
      talk.hidden();
    };
  }, [talk]);
}

/**
 * What arrived for a message this screen was waiting for. It is announced, and
 * the page moves to its start, so that a tired parent doesn't land at the end.
 */
function useArrivals(items: Item[]) {
  const waiting = useRef(new Set<string>());
  const [news, setNews] = useState<"answer" | "help" | null>(null);
  useEffect(() => {
    for (const item of items) {
      if (item.phase === "sending" || item.phase === "answering") {
        waiting.current.add(item.id);
      } else if (item.reply && waiting.current.delete(item.id)) {
        setNews(item.reply.kind === "safety" ? "help" : "answer");
        const answer = document.getElementById(`answer-${item.id}`);
        // The component tests' browser cannot scroll.
        if (answer && "scrollIntoView" in answer) {
          answer.scrollIntoView({ block: "start" });
        }
      }
    }
  }, [items]);
  return news;
}
