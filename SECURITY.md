# Política de segurança

## Como relatar

Relate vulnerabilidades de forma privada pelo [GitHub private vulnerability reporting](https://github.com/RnN90/ecel-azure-001-serverless-logistics/security/advisories/new) deste repositório. Não publique detalhes, credenciais ou evidências sensíveis em Issues ou Pull Requests.

## Escopo

Código, Terraform e workflows do AZURE-001. O repositório não contém credenciais, state, planos nem identificadores de tenant, assinatura ou principals. Operações Azure dependem da Federation Platform, de identidades dedicadas por environment e de aprovação humana.

## Princípios

- Somente dados sintéticos.
- Credenciais, Terraform state, saved plans, `tfvars` e pacotes binários nunca são versionados.
- Sem chaves, SAS ou local auth: Managed Identities e Workload Identity Federation.
- Findings e exit codes brutos permanecem visíveis; exceções exigem aprovação explícita, escopo e prazo. Exceções concedidas ao AWS-001 não se estendem a este LAB, exceto a RS-003 (gate `secrets` DEFERRED, ECEL-FND-013), aplicada por decisão do owner de 05/12/2026 com o mesmo escopo e prazo (28/12/2026, sem renovação automática).
- A baseline **1.0.0 candidate** não constitui suporte de produção.

Consulte os [Security Standards do ECEL](https://github.com/RnN90/ecel/blob/main/docs/ENGINEERING_STANDARDS.md#security-standards).
