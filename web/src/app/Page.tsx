import { useLayoutEffect, useRef, type ReactNode } from "react";
import { WORDS } from "../copy/words";

export const PRODUCT_NAME = "Parvarish";

interface PageProps {
  title: string;
  /** The sign-up step this page is, from 1 to 4. */
  step?: number;
  children?: ReactNode;
}

/**
 * One page: its title, shown as the main heading and in the browser tab, and
 * its content. Titles must never hold anything about a parent or child: the
 * browser keeps them in its history.
 */
export function Page({ title, step, children }: PageProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  const shownTitle = useRef(title);

  // As the page is drawn, not a moment later: what a parent or their phone types
  // in that moment would go nowhere.
  useLayoutEffect(() => {
    document.title = title === PRODUCT_NAME ? title : `${title} | ${PRODUCT_NAME}`;
    // The same page moved on, for example from the email to the code (AX-01).
    if (shownTitle.current !== title) {
      shownTitle.current = title;
      heading.current?.focus();
    }
  }, [title]);

  return (
    <>
      {step !== undefined && (
        <div className="steps">
          <p>{WORDS.step(step)}</p>
          <div aria-hidden="true">
            {[1, 2, 3, 4].map((one) => (
              <span key={one} className={one <= step ? "done" : ""} />
            ))}
          </div>
        </div>
      )}
      {/* tabIndex lets Shell move focus here; it adds no Tab stop. */}
      <h1 ref={heading} tabIndex={-1}>
        {title}
      </h1>
      {children}
    </>
  );
}
