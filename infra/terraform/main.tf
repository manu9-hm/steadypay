locals {
  name = "steadypay-${var.environment}"
}

data "aws_availability_zones" "available" {
  state = "available"
}

module "network" {
  source       = "./modules/network"
  name         = local.name
  cidr         = var.vpc_cidr
  zones        = slice(data.aws_availability_zones.available.names, 0, 3)
  nat_per_zone = var.nat_per_zone
}

module "eks" {
  source             = "./modules/eks"
  name               = local.name
  kubernetes_version = var.kubernetes_version
  vpc_id             = module.network.vpc_id
  subnet_ids         = module.network.private_subnet_ids
  admin_cidrs        = var.admin_cidrs
  nodes              = var.nodes
}

module "database" {
  source     = "./modules/database"
  name       = local.name
  vpc_id     = module.network.vpc_id
  subnet_ids = module.network.database_subnet_ids
  # Only the cluster's own machines can open a connection
  client_security_group_id = module.eks.node_security_group_id
  settings                 = var.database
  protect                  = var.environment == "prod"
}

module "storage" {
  source             = "./modules/storage"
  name               = local.name
  cluster_name       = module.eks.cluster_name
  database_secret    = module.database.secret_arn
  log_retention_days = var.environment == "prod" ? 365 : 30
}

module "jenkins" {
  source           = "./modules/jenkins"
  name             = local.name
  vpc_id           = module.network.vpc_id
  subnet_id        = module.network.private_subnet_ids[0]
  ami_id           = var.jenkins_ami_id
  repository_arn   = module.storage.repository_arn
  cluster_name     = module.eks.cluster_name
  cluster_arn      = module.eks.cluster_arn
  cluster_group_id = module.eks.node_security_group_id
  transfer_bucket  = module.storage.transfer_bucket
}
