variable "project" {
  type    = string
  default = "shop"
}
variable "environment" {
  type    = string
  default = "dev"
}
variable "region" {
  type    = string
  default = "us-east-1"
}
variable "opensearch_instance_type" {
  type    = string
  default = "t3.small.search"
}
variable "aurora_min_acu" {
  type    = number
  default = 0.5
}
variable "aurora_max_acu" {
  type    = number
  default = 2
}
variable "protect_data" {
  description = "true = deletion protection + final snapshot (use for prod)"
  type        = bool
  default     = false
}
variable "waf_rate_limit" {
  description = "Max requests per 5 min per IP before WAF blocks"
  type        = number
  default     = 1000
}
variable "api_throttle_rate" {
  type    = number
  default = 100
}
variable "api_throttle_burst" {
  type    = number
  default = 200
}
variable "log_retention_days" {
  type    = number
  default = 14
}

variable "cloudfront_price_class" {
  type    = string
  default = "PriceClass_200"
}

variable "enable_aurora" {
  description = "Aurora Serverless v2 for orders. Keep false in sandboxes that block RDS; orders then use DynamoDB."
  type        = bool
  default     = false
}



