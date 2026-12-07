PYTHON ?= python3.13
TERRAFORM ?= terraform
ACTIONLINT ?= actionlint
TRIVY ?= trivy
UV ?= uv
PROVIDER_MIRROR ?=
ROOT := terraform/environments/lab
PY_PATHS := src functions tests scripts

.PHONY: quality release repository-check workflow-check python-check terraform-fmt terraform-validate \
	terraform-modules terraform-security package secret-check dependency-check release-package

quality: repository-check workflow-check python-check terraform-fmt terraform-validate terraform-security secret-check package

# Exige acesso ao índice oficial e ao serviço de vulnerabilidades. Sem credenciais cloud.
release: quality dependency-check release-package

repository-check:
	$(PYTHON) -B scripts/repository_checks.py --root .

workflow-check:
	$(ACTIONLINT) -version
	$(ACTIONLINT)

python-check:
	$(PYTHON) -B -c 'import sys; assert (3, 13, 18) <= sys.version_info[:3] < (3, 14)'
	$(PYTHON) -m ruff format --check $(PY_PATHS)
	$(PYTHON) -m ruff check $(PY_PATHS)
	$(PYTHON) -m mypy src scripts/package.py scripts/pipeline.py scripts/frontend.py scripts/remote_modules.py scripts/secrets_gate.py
	PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 $(PYTHON) -B -m pytest -q

terraform-fmt:
	$(TERRAFORM) fmt -check -recursive terraform

# Aquisição (única etapa com rede): módulos do ecel-modules fixados por SHA, em terraform/environments/lab/.terraform.
terraform-modules:
	env -u TF_DATA_DIR CHECKPOINT_DISABLE=1 $(TERRAFORM) -chdir=$(ROOT) get -no-color

# Confere HCL, manifest, SHA e conteúdo dos módulos adquiridos e usa só eles (init -get=false).
terraform-validate:
	@set -eu; $(PYTHON) -B scripts/remote_modules.py > /dev/null; \
		export TF_DATA_DIR=$$(mktemp -d); trap 'rm -rf "$$TF_DATA_DIR"' EXIT; \
		export CHECKPOINT_DISABLE=1 TF_IN_AUTOMATION=1; \
		mkdir "$$TF_DATA_DIR/modules"; cp $(ROOT)/.terraform/modules/modules.json "$$TF_DATA_DIR/modules/"; \
		if [ -n "$(PROVIDER_MIRROR)" ]; then \
			$(TERRAFORM) -chdir=$(ROOT) init -backend=false -input=false -lockfile=readonly -get=false -no-color -plugin-dir="$(PROVIDER_MIRROR)"; \
		else \
			$(TERRAFORM) -chdir=$(ROOT) init -backend=false -input=false -lockfile=readonly -get=false -no-color; \
		fi; \
		$(TERRAFORM) -chdir=$(ROOT) validate -no-color; \
		$(TERRAFORM) -chdir=$(ROOT) test -no-color

# AZ-CD-06: Trivy 0.77.0 fixado por SHA-256, checks embutidos no binário (sem download), HIGH/CRITICAL bloqueiam.
terraform-security:
	@set -eu; $(PYTHON) -B scripts/remote_modules.py > /dev/null; \
		export TRIVY_CACHE_DIR=$$(mktemp -d); trap 'rm -rf "$$TRIVY_CACHE_DIR"' EXIT; \
		test "$$($(TRIVY) --version | head -1)" = "Version: 0.77.0"; \
		TRIVY_DISABLE_TELEMETRY=true TRIVY_SKIP_VERSION_CHECK=true \
			$(TRIVY) config --skip-check-update --exit-code 1 --severity HIGH,CRITICAL terraform; \
		for module in $$($(PYTHON) -B scripts/remote_modules.py); do \
			TRIVY_DISABLE_TELEMETRY=true TRIVY_SKIP_VERSION_CHECK=true \
				$(TRIVY) config --skip-check-update --exit-code 1 --severity HIGH,CRITICAL "$$module"; \
		done

# RS-003 / ECEL-FND-013: DEFERRED até 28/12/2026, sem executar o scanner afetado; BLOCKED fora do escopo ou do prazo.
secret-check:
	$(PYTHON) -B scripts/secrets_gate.py

# ZIP fonte: inspeção e referência de hash. Duas gerações idênticas comprovam a reprodutibilidade.
package:
	@set -eu; work=$$(mktemp -d); trap 'rm -rf "$$work"' EXIT; \
	for app in ingestion consumer query; do \
		$(PYTHON) -B scripts/package.py $$app dist/$$app.zip; \
		$(PYTHON) -B scripts/package.py $$app "$$work/$$app.zip"; \
		cmp dist/$$app.zip "$$work/$$app.zip"; \
	done; \
	sha256sum dist/ingestion.zip dist/consumer.zip dist/query.zip

dependency-check:
	@set -eu; for app in ingestion consumer query; do \
		$(PYTHON) -B -m pip_audit --strict --require-hashes --disable-pip --progress-spinner off \
			-r functions/$$app/requirements.lock; \
	done

# Pacote implantável no Flex sem remote build: wheels Linux x86_64 cp313 verificadas por hash.
# Duas instalações independentes precisam gerar o mesmo ZIP; o smoke importa somente o conteúdo do ZIP.
release-package:
	@set -eu; work=$$(mktemp -d); trap 'rm -rf "$$work"' EXIT; \
	for app in ingestion consumer query; do \
		for build in 1 2; do \
			$(UV) --no-config pip install --quiet --target "$$work/$$app-$$build" --python "$(PYTHON)" \
				--python-version 3.13 --python-platform x86_64-manylinux_2_28 \
				--require-hashes --no-deps --only-binary :all: -r functions/$$app/requirements.lock; \
		done; \
		$(PYTHON) -B scripts/package.py $$app dist/$$app-release.zip --site-packages "$$work/$$app-1"; \
		$(PYTHON) -B scripts/package.py $$app "$$work/$$app-again.zip" --site-packages "$$work/$$app-2"; \
		cmp dist/$$app-release.zip "$$work/$$app-again.zip"; \
		mkdir "$$work/$$app-smoke"; cd "$$work/$$app-smoke"; $(PYTHON) -I -B -m zipfile -e "$(CURDIR)/dist/$$app-release.zip" .; \
		$(PYTHON) -I -S -B -c 'import sys; sys.path[:0] = [".", ".python_packages/lib/site-packages", sys.argv[2]]; import function_app, package; print(sys.argv[1], package.indexed(function_app.app))' $$app "$(CURDIR)/scripts"; \
		cd "$(CURDIR)"; \
	done; \
	sha256sum dist/ingestion-release.zip dist/consumer-release.zip dist/query-release.zip

# Frontend: lockfile congelado, advisories, tipos, testes e build. Roda sem credenciais cloud.
BUN ?= bun
.PHONY: web
web:
	cd web && "$(BUN)" install --frozen-lockfile --ignore-scripts && "$(BUN)" audit && "$(BUN)" run check && "$(BUN)" test && "$(BUN)" run build
