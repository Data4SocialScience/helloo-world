import { useEffect, type ReactNode } from "react";

export const PRODUCT_NAME = "Parvarish";

/**
 * One page: its title, shown as the main heading and in the browser tab, and
 * its content. Titles must never hold anything about a parent or child: the
 * browser keeps them in its history.
 */
export function Page({ title, children }: { title: string; children?: ReactNode }) {
  useEffect(() => {
    document.title = title === PRODUCT_NAME ? title : `${title} | ${PRODUCT_NAME}`;
  }, [title]);

  return (
    <>
      {/* tabIndex lets Shell move focus here; it adds no Tab stop. */}
      <h1 tabIndex={-1}>{title}</h1>
      {children}
    </>
  );
}
