terraform {
  required_version = ">= 1.6"
  required_providers {
    docker = { source = "kreuzwerker/docker", version = "~> 3.0" }
  }
}

resource "docker_network" "app" {
  name     = "${var.project_name}-${var.environment}-net"
  internal = var.internal
  ipam_config {
    subnet = var.subnet_cidr
  }
}
