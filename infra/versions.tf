terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws     = { source = "hashicorp/aws", version = "~> 5.80" }
    archive = { source = "hashicorp/archive", version = "~> 2.4" }
    random  = { source = "hashicorp/random", version = "~> 3.6" }
    time    = { source = "hashicorp/time", version = "~> 0.12" }
  }
}








# terraform {
#   required_version = ">= 1.6.0"
#   required_providers {
#     aws     = { source = "hashicorp/aws", version = "~> 5.80" }
#     archive = { source = "hashicorp/archive", version = "~> 2.4" }
#     random  = { source = "hashicorp/random", version = "~> 3.6" }
#   }
#   # Local state by default. For CI/CD, copy backend.tf.example to backend.tf.
# }
