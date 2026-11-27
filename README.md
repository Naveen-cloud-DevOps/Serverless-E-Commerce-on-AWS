# Serverless E-Commerce on AWS

Terraform + Python implementation of the "Optimized Serverless E-Commerce Architecture on AWS" diagram.

```
Users → WAF → CloudFront ─┬─ S3 (static site, product images)           [/*]
                          └─ API Gateway (HTTP API, JWT, throttling)    [/api/*]
                                ├─ Lambda: catalog ── DynamoDB (products) ──stream──▶ same Lambda ─▶ OpenSearch
                                ├─ Lambda: cart    ── DynamoDB (carts) ──EventBridge "CartCheckedOut"──┐
                                └─ Lambda: orders  ◀──────────────────────────────────────────────────┘
                                       │  └─ Aurora Serverless v2 (orders, via RDS Data API)
                                       └─ SQS FIFO "inventory" ──▶ catalog Lambda (stock decrement)
CI/CD (GitHub Actions + OIDC) → terraform apply + S3 sync + CloudFront invalidation
```

## Diagram → code mapping, and deliberate deviations

| Diagram | Implemented as |
|---|---|
| WAF, CloudFront, S3, API Gateway | `infra/edge.tf`, `infra/api.tf`. One CloudFront domain serves the site (`/*`) and API (`/api/*`), so there is no CORS. WAF is in us-east-1 (CloudFront requirement). |
| Lambda ×3, DynamoDB ×2, OpenSearch, Aurora | `infra/lambdas.tf`, `dynamodb.tf`, `opensearch.tf`, `aurora.tf` |
| SQS between Catalog and Cart | The diagram's arrows are conceptual; I wired them to real data flow: **Order → SQS FIFO → Catalog** (inventory decrement). |
| EventBridge between Cart and Order | Cart publishes `CartCheckedOut`; a rule invokes Orders (10 retries, then DLQ). |
| Fargate option for Order Processing | **Not implemented.** Lambda is the default and is enough for this workload. See "Extending" below. |
| Aurora → S3 arrow | Not implemented (no defined purpose). A natural use would be order-export files. |
| *Not in diagram, but required* | **Cognito** (users must be authenticated for cart/orders) and **DynamoDB Streams → OpenSearch** (to keep search in sync). |

Lambdas call Aurora through the **RDS Data API**, so they run outside the VPC: no NAT gateway, no connection pooling issues.

## Prerequisites
- AWS account + credentials (`aws sts get-caller-identity` works) with admin-level access
- Terraform ≥ 1.6 (≥ 1.10 if you use S3 native state locking), AWS CLI v2, Python 3.9+ with `boto3` (for seeding)

## Deploy (≈ 20 min, mostly OpenSearch + CloudFront creation)

```bash
# 1. Review defaults (region us-east-1) in infra/variables.tf, or override with -var / terraform.tfvars

# 2. Deploy infra + frontend
./scripts/deploy.sh

# 3. Seed products (triggers DynamoDB stream → OpenSearch indexing)
python3 scripts/seed_products.py "$(terraform -chdir=infra output -raw products_table)" us-east-1

# 4. Smoke test
./scripts/smoke_test.sh "$(terraform -chdir=infra output -raw site_url)"
```

## Try it
1. Open `site_url`. Products load, search works (OpenSearch, typo-tolerant).
2. **Sign in** → Cognito hosted UI → *Sign up* (email verification code is sent by Cognito).
3. Add items to the cart → **Checkout**. The UI polls until the order appears (async via EventBridge → Orders → Aurora).
4. Stock decreases a moment later (SQS → Catalog). Refresh to see it (catalog reads are CloudFront-cached for 60 s).

## CI/CD (optional)
```bash
cd bootstrap && terraform init && terraform apply -var github_repo=YOUR_ORG/YOUR_REPO
# (add -var create_oidc_provider=false if the GitHub OIDC provider already exists in your account)
```
Then:
1. Copy `infra/backend.tf.example` → `infra/backend.tf`, set the bucket from `state_bucket`, and run `terraform -chdir=infra init -migrate-state`.
2. In GitHub → Settings → Secrets: `AWS_DEPLOY_ROLE_ARN` (output `deploy_role_arn`) and `TF_STATE_BUCKET`.
3. Push to `main`: validate → plan → apply → frontend sync → CloudFront invalidation. PRs run plan only.

## Debugging
- Logs: CloudWatch `/aws/lambda/shop-dev-{catalog,cart,orders}`, API access logs `/aws/apigw/shop-dev`.
- Failed async work lands in DLQs: `shop-dev-events-dlq` (orders), `shop-dev-inventory-dlq.fifo` (stock), `shop-dev-stream-dlq` (indexing).
- Search empty after seeding? Check the catalog Lambda logs and the `stream-dlq`; OpenSearch needs a few minutes after creation.
- WAF false positives: CloudWatch → WAF metrics / sampled requests.

## Cost (rough, always-on dev stack: ~US$90-130/month)
Biggest items: OpenSearch `t3.small` (~$30-40), Aurora at 0.5 ACU minimum (~$45), WAF (~$10 + per-request), CloudWatch logs. Lambda/DynamoDB/API GW/SQS are pay-per-use. **Run `terraform destroy` when you finish experimenting.** Set `aurora_min_acu = 0` to allow auto-pause (the first request after idle then takes ~15 s and needs retry handling in the Orders Lambda).

## Known limits (be aware before production)
- **Catalog listing uses a DynamoDB `Scan` (100 items).** Fine for a demo; for large catalogs list via OpenSearch with pagination.
- **Implicit OAuth flow** in the frontend is the simplest to read. Production: authorization-code + PKCE, with token refresh.
- **API Gateway's default URL is still publicly reachable** and bypasses WAF. Hardening: add a secret origin header from CloudFront and validate it, or put the API behind a custom domain with a Lambda authorizer check.
- **No payment step.** Checkout confirms the order directly; integrate a PSP (e.g. Stripe) between cart and order.
- **Inventory is eventually consistent** (decrement happens after order creation); overselling is logged, not compensated. Add a reserve-then-confirm saga for strict stock.
- **Single-node OpenSearch, no custom domain/TLS cert** (uses `*.cloudfront.net`). Add ACM + Route 53 for a real domain (cert must be in us-east-1).
- Bootstrap deploy role is `AdministratorAccess` for convenience; scope it down.
- I could not run `terraform validate/apply` in the environment where this was authored (no network). The Python was syntax-checked; run `terraform -chdir=infra validate` first and send me any error so it can be fixed.

## Extending: Fargate for Order Processing
Keep Lambda as the default. To add a container worker: create an ECS cluster + Fargate service with the Orders image, an SQS queue as the EventBridge rule target instead of the Lambda, and port `process_checkout()` from `backend/orders/app.py` into the worker loop (VPC endpoints or NAT are needed for the worker to reach DynamoDB/SQS/RDS Data API).

## Destroy
```bash
terraform -chdir=infra destroy
```
(`protect_data = false` by default so this works; set `true` for production.)
