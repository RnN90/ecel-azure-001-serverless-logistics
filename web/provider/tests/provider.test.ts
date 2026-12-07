import { InteractionRequiredAuthError, type IPublicClientApplication } from '@azure/msal-browser'
import { afterEach, expect, spyOn, test } from 'bun:test'
import { SessionExpired } from '../../shared/session'
import { entraSession } from '../index'

const request = { method: 'GET' as const, url: new URL('https://apim.example/shipments'), signal: AbortSignal.timeout(1_000) }
const client = (overrides: object) =>
  ({
    getAllAccounts: () => [{ username: 'aluno' }],
    acquireTokenSilent: async () => ({ accessToken: 'token' }),
    ...overrides,
  }) as unknown as IPublicClientApplication
const fetchSpy = spyOn(globalThis, 'fetch').mockImplementation((async () => new Response()) as unknown as typeof fetch)
afterEach(() => {
  fetchSpy.mockClear()
})

test('envia o token do usuário no header, sem cookies', async () => {
  await entraSession(client({}), 'scope').send(request)
  const init = fetchSpy.mock.calls[0]![1]!
  expect(init.headers).toEqual({ authorization: 'Bearer token' })
  expect(init.credentials).toBe('omit')
})

test('sem conta ou com interação exigida, a sessão expirou e nada é enviado', async () => {
  const interaction = async () => {
    throw new InteractionRequiredAuthError('interaction_required', '')
  }
  for (const overrides of [{ getAllAccounts: () => [] }, { acquireTokenSilent: interaction }])
    await expect(entraSession(client(overrides), 'scope').send(request)).rejects.toBeInstanceOf(SessionExpired)
  expect(fetchSpy).not.toHaveBeenCalled()
})

test('falha de rede ao renovar o token não é tratada como sessão expirada', async () => {
  const offline = async () => {
    throw new TypeError('rede')
  }
  await expect(entraSession(client({ acquireTokenSilent: offline }), 'scope').send(request)).rejects.toBeInstanceOf(TypeError)
})
