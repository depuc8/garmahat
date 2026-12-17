#!/usr/bin/env bash
# Build the dashboard and zip dist/ for Amplify manual deployment.
# Does NOT call AWS: the orchestrator runs create-deployment / upload / start-deployment.
# Set VITE_GRAPHQL_URL, VITE_USER_POOL_ID, VITE_USER_POOL_CLIENT_ID (stack outputs GraphqlUrl,
# StaffUserPoolId, StaffWebClientId) before running to build the live (non-mock) simulator.
set -euo pipefail

web_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
dash="$web_dir/packages/dashboard"
zip_path="$dash/dist.zip"

cd "$web_dir"
pnpm install --frozen-lockfile
pnpm --filter dashboard build

rm -f "$zip_path"
# Zip the contents of dist/ (index.html at the archive root, as Amplify expects).
(cd "$dash/dist" && zip -qr "$zip_path" .)

echo "$zip_path"
