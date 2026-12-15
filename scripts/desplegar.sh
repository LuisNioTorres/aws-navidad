#!/usr/bin/env bash
# Construye y despliega todo (SAM) y publica el frontend en S3 + CloudFront.
set -euo pipefail
cd "$(dirname "$0")/.."
STACK="${STACK:-navidad-nube}"
if [[ "${1:-}" != "--solo-web" ]]; then
  sam build
  sam deploy --stack-name "$STACK" --capabilities CAPABILITY_IAM CAPABILITY_NAMED_IAM \
    --resolve-s3 --no-confirm-changeset --no-fail-on-empty-changeset \
    ${SAM_PARAMS:+--parameter-overrides $SAM_PARAMS}
fi
out() { aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
aws s3 sync frontend/ "s3://$(out BucketWeb)/" --delete
aws cloudfront create-invalidation --distribution-id "$(out DistribucionId)" --paths "/*" >/dev/null
echo "App: $(out UrlApp)"
