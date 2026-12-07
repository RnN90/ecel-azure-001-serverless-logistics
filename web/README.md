# Frontend do AZURE-001

SPA em React, TypeScript, Vite e Tailwind CSS. Pertence só a este LAB: não depende de outro repositório nem de outro Deploy.

| Diretório | Conteúdo |
| --- | --- |
| `shared/` | Interface, contratos, cliente HTTP, polling e testes. Byte a byte igual no AWS-001 e no AZURE-001 |
| `provider/` | Identidade e rota de envio deste LAB |

Login pelo Microsoft Entra ID com MSAL (Authorization Code com PKCE). Cada chamada leva o token do usuário, e o APIM continua exigindo as roles. A aplicação lê `config.json`, público e gerado pelo Deploy.

## Envio de eventos

- O 202 só indica aceitação. A tela confirma o evento quando o `event_id` aparece no histórico, com polling de até cerca de 30 s.
- Todo retry reenvia o mesmo corpo, inclusive `event_id` e `occurred_at`. O evento sem desfecho fica na aba e sobrevive a reload e novo login.
- Outro evento na mesma sequência aparece como conflito, e reenviar não é oferecido.

## Comandos

`make web`, na raiz do repositório, instala pelo lockfile, consulta advisories, verifica tipos, executa os testes e gera `web/dist`. O Quality usa o Bun 1.4.4, conferido por SHA-256.
