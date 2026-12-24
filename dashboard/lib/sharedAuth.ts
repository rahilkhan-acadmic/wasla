// Sign-in through the shared Basira login (Basira repo,
// docs/plans/p1-platform-login.md, phase P1c): Cognito's login page for the
// shared pool, authorization code with PKCE (oidc-client-ts), the same way
// Rasad and the Basira home page sign in. Signing in once there lets the
// other Basira apps open without a new password or code.
//
// The access token goes to the API, which checks Wasla's client id and the
// `wasla-user` group (src/auth.py). Tokens live in sessionStorage, as with
// the legacy login. All values are public and baked in at build time.
// What happens on each page load is decided in lib/signinFlow.ts.

import { UserManager, WebStorageStateStore, type User } from "oidc-client-ts";
import { CALLBACK_PATH, returnPath } from "./signinFlow";

export const AUTH_MODE: "legacy" | "shared" =
  process.env.NEXT_PUBLIC_AUTH_MODE === "shared" ? "shared" : "legacy";

const AUTHORITY = process.env.NEXT_PUBLIC_SHARED_COGNITO_AUTHORITY ?? "";
const CLIENT_ID = process.env.NEXT_PUBLIC_SHARED_COGNITO_CLIENT_ID ?? "";
const DOMAIN = process.env.NEXT_PUBLIC_SHARED_COGNITO_DOMAIN ?? "";
export const WASLA_GROUP = "wasla-user";

// Per-tab flags (sessionStorage) that stop sign-in loops.
const SIGNED_OUT_KEY = "wasla.shared.signedOut";
const AUTO_TRIED_KEY = "wasla.shared.autoTried";

let _manager: UserManager | null = null;

function manager(): UserManager {
  if (!_manager) {
    const origin = window.location.origin;
    _manager = new UserManager({
      authority: AUTHORITY,
      client_id: CLIENT_ID,
      redirect_uri: `${origin}${CALLBACK_PATH}`,
      post_logout_redirect_uri: `${origin}/`,
      response_type: "code",
      scope: "openid email profile",
      userStore: new WebStorageStateStore({ store: window.sessionStorage }),
      automaticSilentRenew: true,
    });
  }
  return _manager;
}

function flag(key: string): boolean {
  try {
    return window.sessionStorage.getItem(key) === "1";
  } catch {
    return false;
  }
}

function setFlag(key: string, on: boolean): void {
  try {
    if (on) window.sessionStorage.setItem(key, "1");
    else window.sessionStorage.removeItem(key);
  } catch {
    // storage blocked: the flags only prevent loops, so carry on
  }
}

export const signedOutHere = () => flag(SIGNED_OUT_KEY);
export const autoTried = () => flag(AUTO_TRIED_KEY);

export async function storedUser(): Promise<User | null> {
  const u = await manager().getUser();
  return u && !u.expired ? u : null;
}

/** Finishes the sign-in on /auth/callback, then loads the page the user came for. */
export async function completeCallback(): Promise<void> {
  const u = await manager().signinRedirectCallback();
  setFlag(AUTO_TRIED_KEY, false);
  setFlag(SIGNED_OUT_KEY, false);
  const state = u.state as { returnTo?: unknown } | undefined;
  window.location.replace(returnPath(state?.returnTo));
}

/** Sends the user to the shared login page; `auto` marks the once-per-tab try. */
export function startSignIn(auto = false): Promise<void> {
  if (auto) setFlag(AUTO_TRIED_KEY, true);
  else setFlag(SIGNED_OUT_KEY, false);
  const { pathname, search, hash } = window.location;
  const returnTo = `${pathname}${search}${hash}`;
  return manager().signinRedirect({ state: { returnTo: returnPath(returnTo) } });
}

export function hasWaslaAccess(user: User): boolean {
  const groups = user.profile["cognito:groups"];
  return Array.isArray(groups) && groups.includes(WASLA_GROUP);
}

/** The access token for the API, read synchronously from sessionStorage. */
export function sharedAccessToken(): string | null {
  try {
    const raw = window.sessionStorage.getItem(`oidc.user:${AUTHORITY}:${CLIENT_ID}`);
    if (!raw) return null;
    const { access_token, expires_at } = JSON.parse(raw) as {
      access_token?: string;
      expires_at?: number;
    };
    if (!access_token || !expires_at || Date.now() >= expires_at * 1000) return null;
    return access_token;
  } catch {
    return null;
  }
}

/** Signs out here and ends the shared login session (Cognito /logout). */
export async function sharedSignOut(): Promise<void> {
  setFlag(SIGNED_OUT_KEY, true);
  await manager().removeUser();
  const q = new URLSearchParams({ client_id: CLIENT_ID, logout_uri: `${window.location.origin}/` });
  window.location.assign(`https://${DOMAIN}/logout?${q.toString()}`);
}
