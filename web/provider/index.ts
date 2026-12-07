import {
  type AuthenticationResult,
  CacheLookupPolicy,
  InteractionRequiredAuthError,
  type IPublicClientApplication,
  PublicClientApplication,
} from '@azure/msal-browser'
import type { Config } from '../shared/config'
import { JSON_HEADERS, type Session, SessionExpired } from '../shared/session'
import type { Provider } from '../shared/start'

export function entraSession(client: IPublicClientApplication, scope: string): Session {
  const account = () => client.getActiveAccount()

  return {
    user: async () => {
      const current = account()
      return current && { id: current.homeAccountId, name: current.username }
    },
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

/** Quem acabou de entrar vira a única conta da aba: uma sessão anterior expirada não pode assinar por ela. */
export async function adoptAccount(client: IPublicClientApplication, result: AuthenticationResult | null) {
  if (!result) return
  client.setActiveAccount(result.account)
  for (const other of client.getAllAccounts())
    if (other.homeAccountId !== result.account.homeAccountId) await client.clearCache({ account: other })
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
  await adoptAccount(client, await client.handleRedirectPromise().catch(() => null))
  return entraSession(client, scope!)
}

export const provider: Provider = {
  name: 'azure',
  authFields: ['tenant_id', 'client_id', 'scope'],
  submitPath: '/shipments/events',
  createSession,
}
