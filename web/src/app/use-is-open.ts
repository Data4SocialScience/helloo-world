import { useCallback, useEffect, useRef } from "react";

/**
 * Whether the page that asks is still the one on screen. A late answer must not
 * take a parent away from the page they have gone to since.
 */
export function useIsOpen(): () => boolean {
  const isOpen = useRef(false);
  useEffect(() => {
    isOpen.current = true;
    return () => {
      isOpen.current = false;
    };
  }, []);
  return useCallback(() => isOpen.current, []);
}
