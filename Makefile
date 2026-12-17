SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c
UV := uv run --locked --directory backend
CDK := npm --prefix infra run --silent cdk --
export AWS_REGION ?= ap-south-1

.PHONY: dev lint test test-fast contracts synth diff deploy deploy-web smoke eval eval-beds seed seed-relocate seed-sim walkthrough-reset scenario smoke-ui

dev:
	@if podman container exists garmahat-ddb; then podman start garmahat-ddb; else \
		podman run -d --name garmahat-ddb -p 127.0.0.1:8000:8000 \
			docker.io/amazon/dynamodb-local:latest -jar DynamoDBLocal.jar -inMemory -sharedDb; fi

infra/node_modules/.installed: infra/package.json infra/package-lock.json
	npm --prefix infra ci --no-audit --no-fund
	touch $@

lint: infra/node_modules/.installed
	$(UV) python ../tools/lint/no_photo_lint.py
	$(UV) ruff check . ../tools/smoke ../tools/seed ../tools/scenario ../tools/lint/no_photo_lint.py
	$(UV) ruff format --check . ../tools/smoke ../tools/seed ../tools/scenario ../tools/lint/no_photo_lint.py
	npm --prefix infra run lint

test test-fast: infra/node_modules/.installed
	PYTHONPATH="$(CURDIR)$${PYTHONPATH:+:$$PYTHONPATH}" $(UV) pytest -q tests ../tools/smoke $(if $(filter test-fast,$@),-m 'not ddb')
	npm --prefix infra test

contracts:
	$(UV) python generate_contracts.py

synth: infra/node_modules/.installed
	env -u AWS_PROFILE -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN \
		AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null AWS_EC2_METADATA_DISABLED=true \
		CDK_DISABLE_CLI_TELEMETRY=true $(CDK) synth --no-lookups --no-notices --quiet

diff: infra/node_modules/.installed
	$(CDK) diff

deploy: infra/node_modules/.installed
	@tools/ops/check-resolvers.sh
	@logs="$$HOME/garmahat-ops/logs"; mkdir -p "$$logs"; stamp=$$(date -u +%Y%m%dT%H%M%SZ); \
		$(CDK) diff 2>&1 | tee "$$logs/diff-$$stamp.txt"; \
		$(CDK) deploy --all --require-approval never 2>&1 | tee "$$logs/deploy-$$stamp.txt"

seed:
	@$(UV) python ../tools/seed/patna.py

seed-relocate:
	@$(UV) python ../tools/seed/relocate.py

seed-sim:
	@$(UV) python ../tools/seed/sim_phones.py

smoke:
	@out() { aws cloudformation describe-stacks --region ap-south-1 --stack-name Api --query "Stacks[0].Outputs[?OutputKey=='$$1'].OutputValue|[0]" --output text; }; \
		APPSYNC_URL=$$(out GraphqlUrl) STAFF_USER_POOL_ID=$$(out StaffUserPoolId) SMOKE_CLIENT_ID=$$(out SmokeClientId) \
		$(UV) python ../tools/smoke/smoke.py

eval-beds:
	@$(UV) python -m evals.beds

eval:
	@$(UV) python -m evals.runner "$${MODEL:-stub}"

walkthrough-reset:
	@if [ "$$CONFIRM" != RESET ]; then read -r -p "Type RESET to confirm: " answer; \
		[ "$$answer" = RESET ] || { echo "Cancelled."; exit 1; }; fi; \
		fn=$$(aws cloudformation describe-stacks --region ap-south-1 --stack-name Core \
			--query "Stacks[0].Outputs[?contains(OutputKey,'OpsResetFunctionName')].OutputValue|[0]" --output text); \
		tmp=$$(mktemp -d); echo '{}' > $$tmp/in.json; \
		aws lambda invoke --region ap-south-1 --function-name "$$fn" --cli-read-timeout 90 \
			--payload fileb://$$tmp/in.json $$tmp/out.json >/dev/null && cat $$tmp/out.json; echo; rm -rf $$tmp

scenario:
	@if [ -z "$${NAME:-}" ]; then echo "NAME is required (s2, s3, s7 or timers)."; exit 1; fi
	@PYTHONPATH="$(CURDIR)$${PYTHONPATH:+:$$PYTHONPATH}" $(UV) python -m tools.scenario -- "$$NAME"

deploy-web:
	@tools/ops/deploy-web.sh

smoke-ui:
	@tools/ops/ui-smoke.sh
