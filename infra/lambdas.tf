# ---------------- Catalog ----------------
module "catalog" {
  source             = "./modules/lambda_function"
  name               = "${local.name}-catalog"
  source_dir         = "${path.root}/../backend/catalog"
  timeout            = 15
  memory_size        = 256
  log_retention_days = var.log_retention_days
  environment = {
    PRODUCTS_TABLE      = aws_dynamodb_table.products.name
    OPENSEARCH_ENDPOINT = aws_opensearch_domain.search.endpoint
  }
  policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:Scan", "dynamodb:UpdateItem"], Resource = aws_dynamodb_table.products.arn },
      { Effect = "Allow", Action = ["dynamodb:DescribeStream", "dynamodb:GetRecords", "dynamodb:GetShardIterator", "dynamodb:ListStreams"], Resource = aws_dynamodb_table.products.stream_arn },
      { Effect = "Allow", Action = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes", "sqs:ChangeMessageVisibility"], Resource = aws_sqs_queue.inventory.arn },
      { Effect = "Allow", Action = ["sqs:SendMessage"], Resource = aws_sqs_queue.stream_dlq.arn },
      { Effect = "Allow", Action = ["es:ESHttpGet", "es:ESHttpPost", "es:ESHttpPut", "es:ESHttpDelete", "es:ESHttpHead"], Resource = "${aws_opensearch_domain.search.arn}/*" },
    ]
  })
}

resource "aws_lambda_event_source_mapping" "products_stream" {
  event_source_arn                   = aws_dynamodb_table.products.stream_arn
  function_name                      = module.catalog.function_arn
  starting_position                  = "TRIM_HORIZON"
  batch_size                         = 50
  maximum_batching_window_in_seconds = 2
  maximum_retry_attempts             = 3
  bisect_batch_on_function_error     = true
  function_response_types            = ["ReportBatchItemFailures"]
  destination_config {
    on_failure { destination_arn = aws_sqs_queue.stream_dlq.arn }
  }
}

resource "aws_lambda_event_source_mapping" "inventory_queue" {
  event_source_arn        = aws_sqs_queue.inventory.arn
  function_name           = module.catalog.function_arn
  batch_size              = 10
  function_response_types = ["ReportBatchItemFailures"]
}

# ---------------- Cart ----------------
module "cart" {
  source             = "./modules/lambda_function"
  name               = "${local.name}-cart"
  source_dir         = "${path.root}/../backend/cart"
  timeout            = 15
  memory_size        = 256
  log_retention_days = var.log_retention_days
  environment = {
    PRODUCTS_TABLE = aws_dynamodb_table.products.name
    CARTS_TABLE    = aws_dynamodb_table.carts.name
    EVENT_BUS_NAME = aws_cloudwatch_event_bus.shop.name
  }
  policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["dynamodb:GetItem", "dynamodb:BatchGetItem"], Resource = aws_dynamodb_table.products.arn },
      { Effect = "Allow", Action = ["dynamodb:Query", "dynamodb:PutItem", "dynamodb:DeleteItem"], Resource = aws_dynamodb_table.carts.arn },
      { Effect = "Allow", Action = ["events:PutEvents"], Resource = aws_cloudwatch_event_bus.shop.arn },
    ]
  })
}

# ---------------- Orders ----------------
module "orders" {
  source             = "./modules/lambda_function"
  name               = "${local.name}-orders"
  source_dir         = "${path.root}/../backend/orders"
  timeout            = 30
  memory_size        = 256
  log_retention_days = var.log_retention_days
  environment = {
    ORDERS_TABLE        = aws_dynamodb_table.orders.name
    CARTS_TABLE         = aws_dynamodb_table.carts.name
    INVENTORY_QUEUE_URL = aws_sqs_queue.inventory.url
    EVENT_BUS_NAME      = aws_cloudwatch_event_bus.shop.name
    # Empty string = Aurora disabled -> the Lambda uses DynamoDB
    DB_CLUSTER_ARN = try(aws_rds_cluster.orders[0].arn, "")
    DB_SECRET_ARN  = try(aws_rds_cluster.orders[0].master_user_secret[0].secret_arn, "")
    DB_NAME        = try(aws_rds_cluster.orders[0].database_name, "")
  }
  policy_json = jsonencode({
    Version = "2012-10-17"
    Statement = [
      { Effect = "Allow", Action = ["dynamodb:PutItem", "dynamodb:GetItem", "dynamodb:Query"], Resource = aws_dynamodb_table.orders.arn },
      { Effect = "Allow", Action = ["dynamodb:BatchWriteItem", "dynamodb:DeleteItem"], Resource = aws_dynamodb_table.carts.arn },
      { Effect = "Allow", Action = ["sqs:SendMessage"], Resource = aws_sqs_queue.inventory.arn },
      { Effect = "Allow", Action = ["events:PutEvents"], Resource = aws_cloudwatch_event_bus.shop.arn },
      { Effect = "Allow", Action = ["rds-data:ExecuteStatement", "rds-data:BatchExecuteStatement", "rds-data:BeginTransaction", "rds-data:CommitTransaction", "rds-data:RollbackTransaction"], Resource = try(aws_rds_cluster.orders[0].arn, "arn:aws:rds:${var.region}:${local.account_id}:cluster:disabled") },
      { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = try(aws_rds_cluster.orders[0].master_user_secret[0].secret_arn, "arn:aws:secretsmanager:${var.region}:${local.account_id}:secret:disabled") },
    ]
  })
  depends_on = [aws_rds_cluster_instance.writer]
}






















# module "orders" {
#   source             = "./modules/lambda_function"
#   name               = "${local.name}-orders"
#   source_dir         = "${path.root}/../backend/orders"
#   timeout            = 30
#   memory_size        = 256
#   log_retention_days = var.log_retention_days
#   environment = {
#     DB_CLUSTER_ARN      = aws_rds_cluster.orders.arn
#     DB_SECRET_ARN       = aws_rds_cluster.orders.master_user_secret[0].secret_arn
#     DB_NAME             = aws_rds_cluster.orders.database_name
#     CARTS_TABLE         = aws_dynamodb_table.carts.name
#     INVENTORY_QUEUE_URL = aws_sqs_queue.inventory.url
#     EVENT_BUS_NAME      = aws_cloudwatch_event_bus.shop.name
#   }
#   policy_json = jsonencode({
#     Version = "2012-10-17"
#     Statement = [
#       { Effect = "Allow", Action = ["rds-data:ExecuteStatement", "rds-data:BatchExecuteStatement", "rds-data:BeginTransaction", "rds-data:CommitTransaction", "rds-data:RollbackTransaction"], Resource = aws_rds_cluster.orders.arn },
#       { Effect = "Allow", Action = ["secretsmanager:GetSecretValue"], Resource = aws_rds_cluster.orders.master_user_secret[0].secret_arn },
#       { Effect = "Allow", Action = ["dynamodb:BatchWriteItem", "dynamodb:DeleteItem"], Resource = aws_dynamodb_table.carts.arn },
#       { Effect = "Allow", Action = ["sqs:SendMessage"], Resource = aws_sqs_queue.inventory.arn },
#       { Effect = "Allow", Action = ["events:PutEvents"], Resource = aws_cloudwatch_event_bus.shop.arn },
#     ]
#   })
#   depends_on = [aws_rds_cluster_instance.writer]
# }
