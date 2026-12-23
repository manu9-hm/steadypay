output "cluster_name" { value = module.eks.cluster_name }
output "image_repository" { value = module.storage.repository_url }
output "database_host" { value = module.database.host }
output "database_secret_arn" { value = module.database.secret_arn }
output "log_bucket" { value = module.storage.log_bucket }
output "transfer_bucket" { value = module.storage.transfer_bucket }
output "jenkins_instance_id" { value = module.jenkins.instance_id }
