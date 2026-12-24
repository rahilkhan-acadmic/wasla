// Sign-in through the shared Basira login (Basira repo,
// docs/plans/p1-platform-login.md, phase P1c): Cognito's login page for the
// shared pool, authorization code with PKCE (oidc-client-ts), the same way
// Rasad and the Basira home page sign in. Signing in once there lets the
// other Basira apps open without a new password or code.
//
// The access token goes to the API, which checks Wasla's client id and the
// `wasla-user` group (src/auth.py). Tokens live in sessionStorage, as with
// the legacy login. All values are public and baked in at build time.

import { UserManager, WebStorageStateStore, type User } from "oidc-client-ts";

export const AUTH_MODE: "legacy" | "shared" =
  process.env.NEXT_PUBLIC_AUTH_MODE === "shared" ? "shared" : "legacy";

const AUTHORITY = process.env.NEXT_PUBLIC_SHARED_COGNITO_AUTHORITY ?? "";
const CLIENT_ID = process.env.NEXT_PUBLIC_SHARED_COGNITO_CLIENT_ID ?? "";
const DOMAIN = process.env.NEXT_PUBLIC_SHARED_COGNITO_DOMAIN ?? "";
export const WASLA_GROUP = "wasla-user";
export const CALLBACK_PATH = "/auth/callback";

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

/** The signed-in user, after finishing a sign-in when the page is the callback. */
export async function currentUser(): Promise<User | null> {
  const um = manager();
  if (window.location.pathname.replace(/\/$/, "") === CALLBACK_PATH) {
    const u = await um.signinRedirectCallback();
    window.history.replaceState(null, "", "/");
    return u;
  }
  const u = await um.getUser();
  return u && !u.expired ? u : null;
}

export function startSignIn(): Promise<void> {
  return manager().signinRedirect();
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
  await manager().removeUser();
  const q = new URLSearchParams({ client_id: CLIENT_ID, logout_uri: `${window.location.origin}/` });
  window.location.assign(`https://${DOMAIN}/logout?${q.toString()}`);
}
