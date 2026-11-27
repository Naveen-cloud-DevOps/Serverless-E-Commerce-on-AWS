# ---- SQS: order -> catalog inventory decrements (FIFO + DLQ) ----
resource "aws_sqs_queue" "inventory_dlq" {
  name                      = "${local.name}-inventory-dlq.fifo"
  fifo_queue                = true
  sqs_managed_sse_enabled   = true
  message_retention_seconds = 1209600
}

resource "aws_sqs_queue" "inventory" {
  name                        = "${local.name}-inventory.fifo"
  fifo_queue                  = true
  content_based_deduplication = false
  sqs_managed_sse_enabled     = true
  visibility_timeout_seconds  = 60
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.inventory_dlq.arn
    maxReceiveCount     = 5
  })
}

# DLQ for failed DynamoDB-stream -> OpenSearch indexing batches
resource "aws_sqs_queue" "stream_dlq" {
  name                    = "${local.name}-stream-dlq"
  sqs_managed_sse_enabled = true
}

# ---- EventBridge: cart -> order ----
resource "aws_cloudwatch_event_bus" "shop" {
  name = local.name
}

resource "aws_cloudwatch_event_rule" "checkout" {
  name           = "${local.name}-cart-checked-out"
  event_bus_name = aws_cloudwatch_event_bus.shop.name
  event_pattern = jsonencode({
    source        = ["shop.cart"]
    "detail-type" = ["CartCheckedOut"]
  })
}

resource "aws_sqs_queue" "events_dlq" {
  name                    = "${local.name}-events-dlq"
  sqs_managed_sse_enabled = true
}

resource "aws_sqs_queue_policy" "events_dlq" {
  queue_url = aws_sqs_queue.events_dlq.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sqs:SendMessage"
      Resource  = aws_sqs_queue.events_dlq.arn
      Condition = { ArnEquals = { "aws:SourceArn" = aws_cloudwatch_event_rule.checkout.arn } }
    }]
  })
}

resource "aws_cloudwatch_event_target" "orders" {
  rule           = aws_cloudwatch_event_rule.checkout.name
  event_bus_name = aws_cloudwatch_event_bus.shop.name
  target_id      = "orders-lambda"
  arn            = module.orders.function_arn

  retry_policy {
    maximum_retry_attempts       = 10
    maximum_event_age_in_seconds = 3600
  }
  dead_letter_config { arn = aws_sqs_queue.events_dlq.arn }
}

resource "aws_lambda_permission" "events_invoke_orders" {
  statement_id  = "AllowEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = module.orders.function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.checkout.arn
}
