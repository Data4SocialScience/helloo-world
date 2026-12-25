/** What came back from Google. */
export interface GoogleReturn {
  result: "code" | "cancelled" | "failed";
  code?: string;
  returnTo: string;
  inWindow: boolean;
}

export function readGoogleReturn(): GoogleReturn | null {
  return null;
}
