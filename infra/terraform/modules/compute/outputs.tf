output "backend_container_id" { value = docker_container.backend.id }
output "backend_container_name" { value = docker_container.backend.name }
output "backend_url" { value = "http://127.0.0.1:${var.backend_port}" }
