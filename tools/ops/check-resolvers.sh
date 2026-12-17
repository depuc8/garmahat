#!/usr/bin/env bash
# Lint every APPSYNC_JS resolver/function in the synthesized Api stack with AppSync evaluate-code (read-only).
# Run by make deploy before CloudFormation, which only reports "The code contains one or more errors".
S=$(mktemp -d); trap "rm -rf $S" EXIT; rm -rf $S/cdkout $S/fns
(cd ~/garmahat/infra && npx cdk synth --no-lookups --quiet --output $S/cdkout >/dev/null 2>&1) || { echo synth failed; exit 1; }
python3 - "$S" <<'PY'
import json,sys,os
S=sys.argv[1]; t=json.load(open(S+'/cdkout/Api.template.json')); os.makedirs(S+'/fns',exist_ok=True)
for k,r in t['Resources'].items():
    if r['Type'] in ('AWS::AppSync::FunctionConfiguration','AWS::AppSync::Resolver') and isinstance(r['Properties'].get('Code'),str):
        open(f"{S}/fns/{k}.js",'w').write(r['Properties']['Code'])
PY
cd $S/fns; bad=0
for f in *.js; do for fn in request response; do
  e=$(aws appsync evaluate-code --region ap-south-1 --runtime name=APPSYNC_JS,runtimeVersion=1.0.0 --code file://$f \
    --context '{"arguments":{"cityId":"patna","mode":"LIVE"},"stash":{"items":[],"open":[],"volunteers":[],"shelters":[],"weather":[],"collectionPoints":[],"hotspots":[]},"result":{"items":[],"data":{}},"env":{}}' \
    --function $fn --query 'error.codeErrors[].value' --output text 2>&1)
  [ -n "$e" ] && [ "$e" != "None" ] && { echo "$f/$fn: $e" | cut -c1-220; bad=1; }
done; done; echo "checked $(ls | wc -l) files"; exit $bad
