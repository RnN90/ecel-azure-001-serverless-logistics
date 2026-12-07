import {
  CacheLookupPolicy,
  InteractionRequiredAuthError,
  type IPublicClientApplication,
  PublicClientApplication,
} from '@azure/msal-browser'
import type { Config } from '../shared/config'
import { JSON_HEADERS, type Session, SessionExpired } from '../shared/session'
import type { Provider } from '../shared/start'

export function entraSession(client: IPublicClientApplication, scope: string): Session {
  const account = () => client.getAllAccounts()[0] ?? null

  return {
    user: async () => account()?.username ?? null,
    signIn: () => client.loginRedirect({ scopes: [scope] }),
    signOut: () => client.logoutRedirect({ account: account() }),
    async send(request) {
      const current = account()
      if (!current) throw new SessionExpired()
      // Só cache e refresh token: sem iframe oculto, a CSP mantém frame-src 'none'.
      const { accessToken } = await client
        .acquireTokenSilent({
          account: current,
          scopes: [scope],
          cacheLookupPolicy: CacheLookupPolicy.AccessTokenAndRefreshToken,
        })
        .catch((error: unknown) => {
          throw error instanceof InteractionRequiredAuthError ? new SessionExpired() : error
        })
      return fetch(request.url, {
        method: request.method,
        headers: {
          authorization: `Bearer ${accessToken}`,
          ...(request.body === undefined ? {} : JSON_HEADERS),
        },
        body: request.body,
        signal: request.signal,
        credentials: 'omit',
        cache: 'no-store',
      })
    },
  }
}

async function createSession(config: Config): Promise<Session> {
  const { tenant_id, client_id, scope } = config.auth as Record<string, string>
  const origin = `${location.origin}/`
  const client = new PublicClientApplication({
    auth: {
      clientId: client_id!,
      authority: `https://login.microsoftonline.com/${tenant_id}`,
      redirectUri: origin,
      postLogoutRedirectUri: origin,
    },
    // Tokens só nesta aba.
    cache: { cacheLocation: 'sessionStorage' },
  })
  await client.initialize()
  // Login cancelado ou recusado volta para a tela de entrada, em vez de impedir a aplicação de abrir.
  await client.handleRedirectPromise().catch(() => null)
  return entraSession(client, scope!)
}

export const provider: Provider = {
  name: 'azure',
  authFields: ['tenant_id', 'client_id', 'scope'],
  submitPath: '/shipments/events',
  createSession,
}
