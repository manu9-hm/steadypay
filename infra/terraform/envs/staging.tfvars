environment  = "staging"
vpc_cidr     = "10.20.0.0/16"
nat_per_zone = false
nodes        = { instance_types = ["t3.large"], min = 2, max = 4 }
database     = { instance_class = "db.t4g.micro", storage_gb = 20, multi_az = false, backup_days = 1 }
