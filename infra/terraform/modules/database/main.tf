variable "name" { type = string }
variable "vpc_id" { type = string }
variable "subnet_ids" { type = list(string) }
variable "client_security_group_id" { type = string }
variable "protect" { type = bool }
variable "settings" {
  type = object({ instance_class = string, storage_gb = number, multi_az = bool, backup_days = number })
}

resource "aws_db_subnet_group" "this" {
  name       = var.name
  subnet_ids = var.subnet_ids
}

resource "aws_security_group" "this" {
  name        = "${var.name}-database"
  description = "Postgres, reachable from the cluster only"
  vpc_id      = var.vpc_id
}

resource "aws_vpc_security_group_ingress_rule" "postgres" {
  security_group_id            = aws_security_group.this.id
  referenced_security_group_id = var.client_security_group_id
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
}

resource "aws_db_parameter_group" "this" {
  name_prefix = "${var.name}-"
  family      = "postgres17"
  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
  parameter {
    name  = "log_min_duration_statement"
    value = "500"
  }
  lifecycle { create_before_destroy = true }
}

resource "aws_db_instance" "this" {
  identifier     = var.name
  engine         = "postgres"
  engine_version = "17"
  instance_class = var.settings.instance_class
  db_name        = "steadypay"
  username       = "steadypay"

  # AWS makes the password, stores it in Secrets Manager and changes it every week. It never
  # appears in Terraform state, and the app reads the current one for each new connection.
  manage_master_user_password = true

  multi_az               = var.settings.multi_az
  db_subnet_group_name   = aws_db_subnet_group.this.name
  vpc_security_group_ids = [aws_security_group.this.id]
  parameter_group_name   = aws_db_parameter_group.this.name
  publicly_accessible    = false

  allocated_storage     = var.settings.storage_gb
  max_allocated_storage = var.settings.storage_gb * 5
  storage_type          = "gp3"
  storage_encrypted     = true

  backup_retention_period         = var.settings.backup_days
  copy_tags_to_snapshot           = true
  deletion_protection             = var.protect
  skip_final_snapshot             = !var.protect
  final_snapshot_identifier       = var.protect ? "${var.name}-final" : null
  performance_insights_enabled    = var.protect
  enabled_cloudwatch_logs_exports = ["postgresql"]
}

output "host" { value = aws_db_instance.this.address }
output "secret_arn" { value = try(aws_db_instance.this.master_user_secret[0].secret_arn, "") }
