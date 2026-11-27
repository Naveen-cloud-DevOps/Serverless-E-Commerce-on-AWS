resource "aws_db_subnet_group" "this" {
  count      = var.enable_aurora ? 1 : 0
  name       = local.name
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_rds_cluster" "orders" {
  count              = var.enable_aurora ? 1 : 0
  cluster_identifier = "${local.name}-orders"
  engine             = "aurora-postgresql"
  engine_mode        = "provisioned"
  database_name      = "shop"
  master_username    = "shopadmin"

  manage_master_user_password = true
  enable_http_endpoint        = true

  db_subnet_group_name   = aws_db_subnet_group.this[0].name
  vpc_security_group_ids = [aws_security_group.aurora.id]

  storage_encrypted         = true
  backup_retention_period   = 7
  deletion_protection       = var.protect_data
  skip_final_snapshot       = !var.protect_data
  final_snapshot_identifier = var.protect_data ? "${local.name}-orders-final" : null

  serverlessv2_scaling_configuration {
    min_capacity = var.aurora_min_acu
    max_capacity = var.aurora_max_acu
  }
}

resource "aws_rds_cluster_instance" "writer" {
  count              = var.enable_aurora ? 1 : 0
  identifier         = "${local.name}-orders-writer"
  cluster_identifier = aws_rds_cluster.orders[0].id
  instance_class     = "db.serverless"
  engine             = aws_rds_cluster.orders[0].engine
  engine_version     = aws_rds_cluster.orders[0].engine_version
}




















# resource "aws_db_subnet_group" "this" {
#   name       = local.name
#   subnet_ids = aws_subnet.private[*].id
# }

# resource "aws_rds_cluster" "orders" {
#   cluster_identifier = "${local.name}-orders"
#   engine             = "aurora-postgresql"
#   engine_mode        = "provisioned" # Serverless v2 uses "provisioned" + db.serverless
#   database_name      = "shop"
#   master_username    = "shopadmin"

#   manage_master_user_password = true # password generated & stored in Secrets Manager
#   enable_http_endpoint        = true # RDS Data API

#   db_subnet_group_name   = aws_db_subnet_group.this.name
#   vpc_security_group_ids = [aws_security_group.aurora.id]

#   storage_encrypted       = true
#   backup_retention_period = 7
#   deletion_protection     = var.protect_data
#   skip_final_snapshot     = !var.protect_data
#   final_snapshot_identifier = var.protect_data ? "${local.name}-orders-final" : null

#   serverlessv2_scaling_configuration {
#     min_capacity = var.aurora_min_acu
#     max_capacity = var.aurora_max_acu
#   }
# }

# resource "aws_rds_cluster_instance" "writer" {
#   identifier         = "${local.name}-orders-writer"
#   cluster_identifier = aws_rds_cluster.orders.id
#   instance_class     = "db.serverless"
#   engine             = aws_rds_cluster.orders.engine
#   engine_version     = aws_rds_cluster.orders.engine_version
# }
