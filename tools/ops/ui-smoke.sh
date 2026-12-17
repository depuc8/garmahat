#!/usr/bin/env bash
# Orchestrator-only: run the headless UI smoke against the deployed dashboard.
set -euo pipefail
export AWS_REGION=ap-south-1
DASHBOARD_URL=$(aws cloudformation describe-stacks --stack-name Web --region ap-south-1 \
  --query "Stacks[0].Outputs[?OutputKey=='DashboardUrl'].OutputValue" --output text)
TEST_BOT_PASSWORD=$(aws secretsmanager get-secret-value --secret-id garmahat/dev/test-bot \
  --region ap-south-1 --query SecretString --output text)
export DASHBOARD_URL TEST_BOT_PASSWORD SHOT_DIR="${SHOT_DIR:-$HOME/garmahat-ops/logs}"
cd "$(dirname "$0")/../../web" && node e2e/ui-smoke.mjs
