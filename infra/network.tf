# Isolated VPC (no internet, no NAT). Aurora lives here; Lambdas reach it
# through the RDS Data API, so Lambdas do NOT need to be in the VPC.
resource "aws_vpc" "this" {
  cidr_block           = "10.20.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = local.name }
}

resource "aws_subnet" "private" {
  count             = 2
  vpc_id            = aws_vpc.this.id
  cidr_block        = cidrsubnet(aws_vpc.this.cidr_block, 8, count.index)
  availability_zone = data.aws_availability_zones.available.names[count.index]
  tags              = { Name = "${local.name}-private-${count.index}" }
}

resource "aws_security_group" "aurora" {
  name_prefix = "${local.name}-aurora-"
  description = "Aurora - no ingress (Data API only)"
  vpc_id      = aws_vpc.this.id
  lifecycle { create_before_destroy = true }
}
