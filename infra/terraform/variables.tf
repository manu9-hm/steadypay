variable "environment" {
  type = string
  validation {
    condition     = contains(["staging", "prod"], var.environment)
    error_message = "environment must be staging or prod."
  }
}

variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "vpc_cidr" {
  type = string
}

variable "nat_per_zone" {
  description = "One NAT gateway per zone survives a zone outage. A single one is cheaper."
  type        = bool
}

variable "kubernetes_version" {
  type    = string
  default = "1.34"
}

variable "admin_cidrs" {
  description = "Networks that may reach the Kubernetes API from outside the VPC"
  type        = list(string)
  default     = []
}

variable "nodes" {
  type = object({ instance_types = list(string), min = number, max = number })
}

variable "database" {
  type = object({ instance_class = string, storage_gb = number, multi_az = bool, backup_days = number })
}

variable "jenkins_ami_id" {
  description = "Leave empty for the latest Ubuntu 24.04"
  type        = string
  default     = ""
}
