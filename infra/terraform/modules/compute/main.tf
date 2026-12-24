terraform {
  required_version = ">= 1.6"
  required_providers {
    docker = { source = "kreuzwerker/docker", version = "~> 3.0" }
  }
}

resource "docker_image" "backend" {
  name         = var.backend_image
  keep_locally = true
}

resource "docker_container" "backend" {
  name    = "${var.project_name}-${var.environment}-backend"
  image   = docker_image.backend.image_id
  restart = "unless-stopped"
  env     = [for k, v in var.env_vars : "${k}=${v}"]
  networks_advanced {
    name = var.network_name
  }
  ports {
    internal = 8000
    external = var.backend_port
  }
  depends_on = [docker_image.backend]
}
