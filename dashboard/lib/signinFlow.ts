// What the dashboard does on page load with the shared Basira login
// (NEXT_PUBLIC_AUTH_MODE=shared). Pure functions, so tests can run them
// without a browser (tests/test_signin_flow.mjs).
//
// - On /auth/callback, finish the sign-in, then load the page the user came
//   for with a full navigation. The callback route itself renders nothing,
//   and changing the address without loading a page left a blank screen.
// - Signed out, on arrival (from the Basira home page tile or a bookmark), go
//   straight to the shared login page once per tab. Not after the user signed
//   out here, and not again if that try came back without a user, so a
//   refused or failed sign-in shows the Sign in button instead of looping.

export const CALLBACK_PATH = "/auth/callback";

export type Step =
  | { kind: "complete-callback" }
  | { kind: "render" }
  | { kind: "no-access" }
  | { kind: "auto-sign-in" }
  | { kind: "show-sign-in"; error?: string };

export interface PageState {
  path: string;
  search: string;
  hasUser: boolean;
  hasAccess: boolean;
  signedOutHere: boolean;
  autoTried: boolean;
}

export function isCallback(path: string): boolean {
  return path.replace(/\/$/, "") === CALLBACK_PATH;
}

export function decide(s: PageState): Step {
  if (isCallback(s.path)) {
    const error = new URLSearchParams(s.search).get("error");
    return error ? { kind: "show-sign-in", error } : { kind: "complete-callback" };
  }
  if (s.hasUser) return s.hasAccess ? { kind: "render" } : { kind: "no-access" };
  if (s.signedOutHere || s.autoTried) return { kind: "show-sign-in" };
  return { kind: "auto-sign-in" };
}

/** Where to go after the callback: a same-site path only, else "/". */
export function returnPath(target: unknown): string {
  if (typeof target !== "string" || !target.startsWith("/") || target.startsWith("//")) return "/";
  if (target.startsWith("\\") || target.includes("\\") || isCallback(target.split("?")[0])) return "/";
  return target;
}
