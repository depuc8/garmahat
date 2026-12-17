#!/usr/bin/env bash
# Orchestrator only (E8, E12): build the dashboard against the deployed Api stack and
# publish it to Amplify Hosting with a manual deployment (no Git connection).
set -euo pipefail
export AWS_REGION=ap-south-1 AWS_DEFAULT_REGION=ap-south-1
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"

outputs() {
  aws cloudformation describe-stacks --stack-name "$1" --region ap-south-1 \
    --query 'Stacks[0].Outputs' --output json
}
pick() { python3 -c 'import json,sys;d={o["OutputKey"]:o["OutputValue"] for o in json.loads(sys.argv[1])};print(next(v for k,v in d.items() if sys.argv[2] in k))' "$1" "$2"; }

api=$(outputs Api); web=$(outputs Web)
export VITE_GRAPHQL_URL=$(pick "$api" GraphqlUrl)
export VITE_USER_POOL_ID=$(pick "$api" StaffUserPoolId)
export VITE_USER_POOL_CLIENT_ID=$(pick "$api" StaffWebClientId)
export VITE_VOL_USER_POOL_CLIENT_ID=$(pick "$api" VolunteerWebClientId)
export VITE_REPORT_API_URL=$(pick "$api" ReportApiUrl)
# Dashboard read resolvers are live since 17 Dec 13:20; VITE_DASH_MOCK=1 brings back labelled sample data.
export VITE_DASH_MOCK="${VITE_DASH_MOCK:-0}"
# Amazon Location browser key (restricted by referrer to the dashboard). It ends up in the public bundle by
# design; it is never printed here or committed.
map_key_name=$(pick "$web" MapKeyName 2>/dev/null || true)
if [ -n "$map_key_name" ]; then
  map_key=$(aws location describe-key --key-name "$map_key_name" --region ap-south-1 --query Key --output text)
  export VITE_MAP_STYLE_URL="https://maps.geo.ap-south-1.amazonaws.com/v2/styles/Standard/descriptor?key=${map_key}&color-scheme=Dark"
fi
app_id=$(pick "$web" AmplifyAppId)

zip_path=$("$repo/web/scripts/deploy-amplify.sh" | tail -1)

dep=$(aws amplify create-deployment --app-id "$app_id" --branch-name main --region ap-south-1 --output json)
job_id=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1])["jobId"])' "$dep")
url=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1])["zipUploadUrl"])' "$dep")
curl -sS --fail -X PUT -H 'Content-Type: application/zip' --data-binary @"$zip_path" "$url" >/dev/null
aws amplify start-deployment --app-id "$app_id" --branch-name main --job-id "$job_id" --region ap-south-1 >/dev/null

for _ in $(seq 1 40); do
  status=$(aws amplify get-job --app-id "$app_id" --branch-name main --job-id "$job_id" \
    --region ap-south-1 --query 'job.summary.status' --output text)
  case "$status" in SUCCEED) echo "web deployed: $(pick "$web" DashboardUrl)"; exit 0 ;;
    FAILED|CANCELLED) echo "web deploy $status (job $job_id)"; exit 1 ;; esac
  sleep 3
done
echo "web deploy still $status after 2 min (job $job_id)"; exit 1
