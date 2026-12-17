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
# The volunteer app is served from /v/ inside the same Amplify app (VITE_VOL_USER_POOL_CLIENT_ID for live sign-in).
pnpm --filter volunteer build
rm -rf "$dash/dist/v"
mkdir -p "$dash/dist/v"
cp -r "$web_dir/packages/volunteer/dist/." "$dash/dist/v/"
# The public report form is served from /r/ (VITE_REPORT_API_URL = stack output ReportApiUrl).
pnpm --filter report build
rm -rf "$dash/dist/r"
mkdir -p "$dash/dist/r"
cp -r "$web_dir/packages/report/dist/." "$dash/dist/r/"

rm -f "$zip_path"
# Zip the contents of dist/ (index.html at the archive root, as Amplify expects).
(cd "$dash/dist" && zip -qr "$zip_path" .)

echo "$zip_path"
