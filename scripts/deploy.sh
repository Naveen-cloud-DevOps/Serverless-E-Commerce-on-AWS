#!/usr/bin/env bash
# Full deploy: infra -> frontend -> CloudFront invalidation.   AUTO_APPROVE=1 to skip the prompt.
set -euo pipefail
cd "$(dirname "$0")/../infra"
terraform init -input=false
if [[ "${AUTO_APPROVE:-}" == "1" ]]; then terraform apply -input=false -auto-approve; else terraform apply -input=false; fi
BUCKET=$(terraform output -raw frontend_bucket)
DIST=$(terraform output -raw cloudfront_distribution_id)
# config.js is owned by Terraform, so exclude it (also protects it from --delete)
aws s3 sync ../frontend "s3://${BUCKET}" --delete --exclude "config.js"
aws cloudfront create-invalidation --distribution-id "$DIST" --paths "/*" >/dev/null
echo "Deployed: $(terraform output -raw site_url)"
