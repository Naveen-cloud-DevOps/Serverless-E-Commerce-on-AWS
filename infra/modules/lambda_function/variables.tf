variable "name" { type = string }
variable "source_dir" { type = string }
variable "policy_json" { type = string }
variable "environment" { type = map(string) }
variable "handler" {
  type    = string
  default = "app.handler"
}
variable "runtime" {
  type    = string
  default = "python3.12"
}
variable "timeout" {
  type    = number
  default = 15
}
variable "memory_size" {
  type    = number
  default = 256
}
variable "log_retention_days" {
  type    = number
  default = 14
}
