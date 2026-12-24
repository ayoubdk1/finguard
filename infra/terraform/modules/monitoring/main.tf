terraform {
  required_version = ">= 1.6"
  required_providers {
    docker = { source = "kreuzwerker/docker", version = "~> 3.0" }
  }
}

resource "docker_image" "prometheus" {
  name         = var.prometheus_image
  keep_locally = true
}

resource "docker_container" "prometheus" {
  name    = "${var.project_name}-${var.environment}-prometheus"
  image   = docker_image.prometheus.image_id
  restart = "unless-stopped"
  networks_advanced {
    name = var.network_name
  }
  ports {
    internal = 9090
    external = var.prometheus_port
  }
  labels {
    label = "finguard.target"
    value = var.scrape_target
  }
  depends_on = [docker_image.prometheus]
}
