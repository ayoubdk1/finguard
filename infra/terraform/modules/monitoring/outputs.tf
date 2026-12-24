output "prometheus_container_id" { value = docker_container.prometheus.id }
output "prometheus_url" { value = "http://127.0.0.1:${var.prometheus_port}" }
