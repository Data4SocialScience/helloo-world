// A fault's own text can hold a nickname or an email, so it is never logged.
// This says only that something failed.

export function noteFault(): void {
  console.error("Parvarish: something failed on this page.");
}

/** Also covers faults outside React, which the browser would print in full. */
export function silenceRawFaults(): void {
  for (const kind of ["error", "unhandledrejection"]) {
    window.addEventListener(kind, (event) => {
      event.preventDefault();
      noteFault();
    });
  }
}
