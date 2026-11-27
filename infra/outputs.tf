output "site_url" { value = "https://${aws_cloudfront_distribution.this.domain_name}" }
output "cloudfront_distribution_id" { value = aws_cloudfront_distribution.this.id }
output "frontend_bucket" { value = aws_s3_bucket.frontend.id }
output "api_direct_url" { value = aws_apigatewayv2_api.this.api_endpoint }
output "products_table" { value = aws_dynamodb_table.products.name }
output "user_pool_id" { value = aws_cognito_user_pool.this.id }
output "opensearch_endpoint" { value = aws_opensearch_domain.search.endpoint }
output "aurora_cluster_arn" { value = aws_rds_cluster.orders.arn }
