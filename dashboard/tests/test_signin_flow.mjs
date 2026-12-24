// Tests of lib/signinFlow.ts (the shared-login steps on page load), with no
// browser and no extra packages: the module is transpiled with the
// TypeScript compiler already in devDependencies, then imported.
// Run from dashboard/: npm test
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import ts from "typescript";

const src = readFileSync(fileURLToPath(new URL("../lib/signinFlow.ts", import.meta.url)), "utf8");
const js = ts.transpileModule(src, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2020 },
}).outputText;
const file = join(mkdtempSync(join(tmpdir(), "signin-flow-")), "signinFlow.mjs");
writeFileSync(file, js);
const { decide, returnPath } = await import(pathToFileURL(file).href);

const base = {
  path: "/",
  search: "",
  hasUser: false,
  hasAccess: false,
  signedOutHere: false,
  autoTried: false,
};

test("the callback finishes the sign-in instead of rendering the blank callback page", () => {
  // The bug: after the callback the address changed to "/" but the empty
  // callback page stayed on screen until a reload.
  assert.deepEqual(decide({ ...base, path: "/auth/callback", search: "?code=x&state=y" }), {
    kind: "complete-callback",
  });
  assert.deepEqual(decide({ ...base, path: "/auth/callback/", hasUser: true, hasAccess: true }), {
    kind: "complete-callback",
  });
});

test("after the callback the user lands on the page they came for", () => {
  assert.equal(returnPath("/#/market/us"), "/#/market/us");
  assert.equal(returnPath("/"), "/");
  assert.equal(returnPath(undefined), "/");
});

test("the return path never leaves the site or returns to the callback", () => {
  for (const bad of ["https://evil.example/", "//evil.example/", "/\\evil.example", "javascript:x",
                     "/auth/callback", "/auth/callback?code=1", 42]) {
    assert.equal(returnPath(bad), "/", String(bad));
  }
});

test("arriving signed out goes straight to the shared login, once", () => {
  assert.deepEqual(decide(base), { kind: "auto-sign-in" });
  assert.deepEqual(decide({ ...base, path: "/", search: "" , autoTried: true }), {
    kind: "show-sign-in",
  });
});

test("signing out here does not sign the user straight back in", () => {
  assert.deepEqual(decide({ ...base, signedOutHere: true }), { kind: "show-sign-in" });
});

test("a refused or failed sign-in shows the error, with no loop", () => {
  assert.deepEqual(
    decide({ ...base, path: "/auth/callback", search: "?error=access_denied&state=y" }),
    { kind: "show-sign-in", error: "access_denied" },
  );
});

test("a signed-in user renders, or sees no-access without the Wasla group", () => {
  assert.deepEqual(decide({ ...base, hasUser: true, hasAccess: true }), { kind: "render" });
  assert.deepEqual(decide({ ...base, hasUser: true, hasAccess: false }), { kind: "no-access" });
});
