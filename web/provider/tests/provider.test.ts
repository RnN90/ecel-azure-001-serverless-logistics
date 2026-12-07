import { InteractionRequiredAuthError, type IPublicClientApplication } from '@azure/msal-browser'
import { afterEach, expect, spyOn, test } from 'bun:test'
import { SessionExpired } from '../../shared/session'
import { adoptAccount, entraSession } from '../index'

const request = { method: 'GET' as const, url: new URL('https://apim.example/shipments'), signal: AbortSignal.timeout(1_000) }
const client = (overrides: object) =>
  ({
    getActiveAccount: () => ({ homeAccountId: 'b', username: 'aluno' }),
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
  for (const overrides of [{ getActiveAccount: () => null }, { acquireTokenSilent: interaction }])
    await expect(entraSession(client(overrides), 'scope').send(request)).rejects.toBeInstanceOf(SessionExpired)
  expect(fetchSpy).not.toHaveBeenCalled()
})

test('falha de rede ao renovar o token não é tratada como sessão expirada', async () => {
  const offline = async () => {
    throw new TypeError('rede')
  }
  await expect(entraSession(client({ acquireTokenSilent: offline }), 'scope').send(request)).rejects.toBeInstanceOf(TypeError)
})

test('novo login ativa a conta que entrou e descarta a anterior', async () => {
  const [old, current] = [{ homeAccountId: 'a' }, { homeAccountId: 'b' }]
  const active: unknown[] = []
  const cleared: unknown[] = []
  const fake = client({
    getAllAccounts: () => [old, current],
    setActiveAccount: (account: unknown) => active.push(account),
    clearCache: async (options: unknown) => cleared.push(options),
  })
  await adoptAccount(fake, null)
  expect([active, cleared]).toEqual([[], []])
  await adoptAccount(fake, { account: current } as never)
  expect([active, cleared]).toEqual([[current], [{ account: old }]])
  expect(await entraSession(fake, 'scope').user()).toEqual({ id: 'b', name: 'aluno' })
})
