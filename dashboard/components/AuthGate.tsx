"use client";

import { createContext, useContext, useEffect, useState } from "react";
import { hasValidSession, signOut } from "../lib/auth";
import {
  AUTH_MODE,
  currentUser,
  hasWaslaAccess,
  sharedSignOut,
  startSignIn,
} from "../lib/sharedAuth";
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
function SharedGate({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<SharedState>("loading");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    currentUser()
      .then((u) => setState(!u ? "signedOut" : hasWaslaAccess(u) ? "signedIn" : "noAccess"))
      .catch((e: unknown) => {
        setError(e instanceof Error ? e.message : String(e));
        setState("error");
      });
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
            <button type="button" className="button-primary" onClick={() => void startSignIn()}>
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
