"use client";

import { createContext, useContext, useEffect, useState } from "react";
import { hasValidSession, signOut } from "../lib/auth";
import {
  AUTH_MODE,
  autoTried,
  completeCallback,
  hasWaslaAccess,
  sharedSignOut,
  signedOutHere,
  startSignIn,
  storedUser,
} from "../lib/sharedAuth";
import { decide } from "../lib/signinFlow";
import LoginForm from "./LoginForm";
import Logo from "./Logo";

// Lets the app shell's top-bar sign-out button end the session without
// AuthGate having to render any navigation itself.
const SignOutContext = createContext<() => void>(() => {});

export function useSignOut(): () => void {
  return useContext(SignOutContext);
}

type SharedState = "loading" | "signedOut" | "noAccess" | "signedIn" | "error";

// Sign-in through the shared Basira login (NEXT_PUBLIC_AUTH_MODE=shared).
// The steps are decided in lib/signinFlow.ts.
function SharedGate({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<SharedState>("loading");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const fail = (e: unknown) => {
      setError(e instanceof Error ? e.message : String(e));
      setState("error");
    };
    storedUser()
      .then((u) => {
        const step = decide({
          path: window.location.pathname,
          search: window.location.search,
          hasUser: u !== null,
          hasAccess: u !== null && hasWaslaAccess(u),
          signedOutHere: signedOutHere(),
          autoTried: autoTried(),
        });
        switch (step.kind) {
          case "complete-callback":
            // Loads the page the user came for; this page stays blank meanwhile.
            completeCallback().catch(fail);
            return;
          case "auto-sign-in":
            startSignIn(true).catch(fail);
            return;
          case "render":
            setState("signedIn");
            return;
          case "no-access":
            setState("noAccess");
            return;
          case "show-sign-in":
            if (step.error) {
              setError(step.error);
              setState("error");
            } else {
              setState("signedOut");
            }
        }
      })
      .catch(fail);
  }, []);

  if (state === "loading") return null;
  if (state === "signedIn") {
    return (
      <SignOutContext.Provider value={() => void sharedSignOut()}>
        {children}
      </SignOutContext.Provider>
    );
  }
  return (
    <div className="login-screen">
      <section className="card login-card">
        <div className="login-brand">
          <Logo size={36} />
          <span className="brand-name">WASLA</span>
        </div>
        <h2>Sign in</h2>
        {state === "noAccess" ? (
          <>
            <p>Your Basira account has no Wasla access. An admin can add you to the Wasla group.</p>
            <button type="button" className="button-primary" onClick={() => void sharedSignOut()}>
              Sign out
            </button>
          </>
        ) : (
          <>
            {state === "error" && <p role="alert">Sign-in did not complete: {error}</p>}
            <p>Sign in with your Basira account.</p>
            <button type="button" className="button-primary" onClick={() => void startSignIn(false)}>
              Sign in
            </button>
          </>
        )}
      </section>
    </div>
  );
}

// The legacy login: Wasla's own user pool and LoginForm (removed in phase P1e).
function LegacyGate({ children }: { children: React.ReactNode }) {
  const [authenticated, setAuthenticated] = useState<boolean | null>(null);

  useEffect(() => {
    setAuthenticated(hasValidSession());
  }, []);

  if (authenticated === null) {
    return null;
  }

  if (!authenticated) {
    return <LoginForm onAuthenticated={() => setAuthenticated(true)} />;
  }

  return (
    <SignOutContext.Provider
      value={() => {
        signOut();
        setAuthenticated(false);
      }}
    >
      {children}
    </SignOutContext.Provider>
  );
}

export default function AuthGate({ children }: { children: React.ReactNode }) {
  return AUTH_MODE === "shared" ? (
    <SharedGate>{children}</SharedGate>
  ) : (
    <LegacyGate>{children}</LegacyGate>
  );
}
