environment  = "prod"
vpc_cidr     = "10.30.0.0/16"
nat_per_zone = true
nodes        = { instance_types = ["m7i.large", "m6i.large"], min = 3, max = 12 }
database     = { instance_class = "db.m7g.large", storage_gb = 100, multi_az = true, backup_days = 14 }
