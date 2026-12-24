# Moving Wasla to the shared Basira login (phase P1c)

Plan: Basira repo, `docs/plans/p1-platform-login.md`. One Cognito user pool (Basira's platform
account) signs people in to the Basira home page, Rasad and Wasla. Wasla's own pool
(`distress-model-auth`) stays in place as the rollback until phase P1e.

## What changed in the code

- **API** (`src/auth.py`): accepts tokens from both pools. A shared-pool token must be an
  **access** token for Wasla's client (`SHARED_COGNITO_CLIENT_ID`) and carry the `wasla-user`
  group; any other shared-pool user gets 403. Legacy ID tokens work as before.
- **Lambda stack**: `SharedCognitoUserPoolId` and `SharedCognitoClientId` parameters (blank
  default = shared tokens refused).
- **Dashboard**: `NEXT_PUBLIC_AUTH_MODE` picks the sign-in. `legacy` (default) keeps
  `LoginForm`; `shared` sends the user to the shared login page (code + PKCE, `oidc-client-ts`),
  returns to `/auth/callback`, and shows "no Wasla access" without the group. A **Basira** link
  in the top bar appears once `NEXT_PUBLIC_BASIRA_HOME_URL` is set.
- **deploy.yml**: passes the shared ids (public values) and the mode (`WASLA_AUTH_MODE`, now
  `legacy`); copies `auth/callback.html` to the key `auth/callback`, since the distribution has
  no rewrite.

## Switching over without a lockout (each step with the Owner's go)

1. **Merge this change.** Deploys with `WASLA_AUTH_MODE: legacy`: the dashboard and sign-in look
   the same; the API also accepts shared tokens. Check: sign in with the legacy login as today.
2. **Create the Owner's user in the shared pool** (Basira repo, `platform-infra/README.md`) with
   the `wasla-user` group, and sign in once on the shared login page to set the password and TOTP.
3. **Switch the dashboard:** set `WASLA_AUTH_MODE: shared` in `deploy.yml` (and
   `BASIRA_HOME_URL` if the home page is live) and merge. Check: Sign in goes to the shared
   login page and back, and the pages load.
4. **If anything fails:** set `WASLA_AUTH_MODE: legacy` and merge; the legacy pool and its user
   are untouched.
5. **Phase P1e (after two quiet weeks):** remove the legacy path from `src/auth.py`, the
   dashboard and `deploy.yml`, then the `distress-model-auth` stack.
