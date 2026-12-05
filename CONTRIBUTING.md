# Contribuir com o AZURE-001

Este repositório mantém o código, a infraestrutura, os workflows e as decisões do AZURE-001. Padrões globais pertencem à governança; módulos reutilizáveis pertencem ao catálogo de módulos; o contrato v1 pertence ao AWS-001 e é copiado aqui somente com conferência byte a byte.

## Fluxo

1. Abra uma Issue descrevendo o requisito concreto, o consumidor e o critério de aceite.
2. Trabalhe em uma branch curta (`feat/`, `fix/`, `docs/` ou `refactor/`).
3. Abra um Pull Request preenchendo o template: motivação, validação, segurança, custos e Rollback.
4. A integração em `main` é feita por squash merge, com mensagem no padrão Conventional Commits, depois do CI aprovado.

## Validação

Execute `make release` com a toolchain fixada (veja o [README](README.md#exercício-local)) e informe no PR os resultados e o que não pôde ser verificado. Nenhuma operação cloud é executada fora do `deploy.yml` e do `cleanup.yml`.

## Padrões

Siga os [Engineering Standards](https://github.com/RnN90/ecel/blob/main/docs/ENGINEERING_STANDARDS.md) e a [política de documentação](https://github.com/RnN90/ecel/blob/main/docs/LANGUAGE_POLICY.md): prosa em PT-BR com terminologia técnica em inglês. Nunca versione credenciais, Terraform state, dados reais ou evidências privadas.
