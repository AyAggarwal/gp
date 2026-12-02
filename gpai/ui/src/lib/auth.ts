import { UserManager, WebStorageStateStore, type User } from "oidc-client-ts";

// Sign-in with Entra: OpenID Connect, authorization code with PKCE, at the issuer /auth/config names, the user kept
// in sessionStorage. The redirect URI is / (the one the app registration lists).
export const APP_BASE = "/";

type SignInConfig = { authority: string; client_id: string; scope: string };

let manager: UserManager | null = null;

async function signer(): Promise<UserManager> {
  if (manager) return manager;
  const response = await fetch("/auth/config");
  const config = (await response.json()) as SignInConfig | null;
  if (!config) throw new Error("This server has no sign-in configured.");
  manager = new UserManager({
    authority: config.authority,
    client_id: config.client_id,
    scope: config.scope,
    redirect_uri: location.origin + APP_BASE,
    post_logout_redirect_uri: location.origin + APP_BASE,
    userStore: new WebStorageStateStore({ store: window.sessionStorage }),
    stateStore: new WebStorageStateStore({ store: window.sessionStorage }),
  });
  return manager;
}

// The signed-in user after a redirect back from the issuer, or the stored one; null when nobody is signed in.
export async function currentUser(): Promise<User | null> {
  const users = await signer();
  const params = new URLSearchParams(location.search);
  if (params.has("code") && params.has("state")) {
    await users.signinRedirectCallback();
    history.replaceState(null, "", APP_BASE);
  }
  let user = await users.getUser();
  if (user && user.expired) user = await users.signinSilent().catch(() => null);
  return user;
}

export async function signIn(): Promise<void> {
  await (await signer()).signinRedirect();
}

export async function signOut(): Promise<void> {
  await (await signer()).signoutRedirect();
}

// The bearer token for an API call; signs in again when the session has ended.
export async function token(): Promise<string> {
  const user = await currentUser();
  if (!user) {
    await signIn();
    throw new Error("Signing in again...");
  }
  return user.access_token;
}
