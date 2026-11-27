locals {
  fn_invoke_arn = {
    catalog = module.catalog.invoke_arn
    cart    = module.cart.invoke_arn
    orders  = module.orders.invoke_arn
  }
  fn_name = {
    catalog = module.catalog.function_name
    cart    = module.cart.function_name
    orders  = module.orders.function_name
  }
  routes = {
    "GET /api/products"                  = { fn = "catalog", auth = false }
    "GET /api/products/{productId}"      = { fn = "catalog", auth = false }
    "GET /api/search"                    = { fn = "catalog", auth = false }
    "GET /api/cart"                      = { fn = "cart", auth = true }
    "POST /api/cart/items"               = { fn = "cart", auth = true }
    "DELETE /api/cart/items/{productId}" = { fn = "cart", auth = true }
    "POST /api/cart/checkout"            = { fn = "cart", auth = true }
    "GET /api/orders"                    = { fn = "orders", auth = true }
    "GET /api/orders/{orderId}"          = { fn = "orders", auth = true }
  }
}

resource "aws_apigatewayv2_api" "this" {
  name          = local.name
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_authorizer" "jwt" {
  api_id           = aws_apigatewayv2_api.this.id
  name             = "cognito"
  authorizer_type  = "JWT"
  identity_sources = ["$request.header.Authorization"]
  jwt_configuration {
    audience = [aws_cognito_user_pool_client.web.id]
    issuer   = "https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.this.id}"
  }
}

resource "aws_apigatewayv2_integration" "fn" {
  for_each               = local.fn_invoke_arn
  api_id                 = aws_apigatewayv2_api.this.id
  integration_type       = "AWS_PROXY"
  integration_uri        = each.value
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "r" {
  for_each           = local.routes
  api_id             = aws_apigatewayv2_api.this.id
  route_key          = each.key
  target             = "integrations/${aws_apigatewayv2_integration.fn[each.value.fn].id}"
  authorization_type = each.value.auth ? "JWT" : "NONE"
  authorizer_id      = each.value.auth ? aws_apigatewayv2_authorizer.jwt.id : null
}

resource "aws_lambda_permission" "apigw" {
  for_each      = local.fn_name
  statement_id  = "AllowAPIGW"
  action        = "lambda:InvokeFunction"
  function_name = each.value
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.this.execution_arn}/*/*"
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/apigw/${local.name}"
  retention_in_days = var.log_retention_days
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.this.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_rate_limit  = var.api_throttle_rate
    throttling_burst_limit = var.api_throttle_burst
  }

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api.arn
    format = jsonencode({
      requestId        = "$context.requestId"
      ip               = "$context.identity.sourceIp"
      requestTime      = "$context.requestTime"
      routeKey         = "$context.routeKey"
      status           = "$context.status"
      responseLatency  = "$context.responseLatency"
      integrationError = "$context.integrationErrorMessage"
    })
  }
}
