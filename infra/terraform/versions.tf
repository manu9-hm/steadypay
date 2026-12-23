terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 6.14" }
  }
  # Bucket and key are given at init time: terraform init -backend-config=envs/staging.backend (copy the .example file)
  backend "s3" {
    use_lockfile = true
    encrypt      = true
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = "steadypay", Environment = var.environment, ManagedBy = "terraform" }
  }
}
