terraform {
  required_version = ">= 1.6"
  required_providers {
    docker = { source = "kreuzwerker/docker", version = "~> 3.0" }
  }
}

provider "docker" {}

module "network" {
  source       = "../../modules/network"
  project_name = var.project_name
  environment  = var.environment
  subnet_cidr  = var.subnet_cidr
}

module "compute" {
  source        = "../../modules/compute"
  project_name  = var.project_name
  environment   = var.environment
  network_name  = module.network.network_name
  backend_image = var.backend_image
  backend_port  = var.backend_port
  env_vars      = var.backend_env
  depends_on    = [module.network]
}

module "monitoring" {
  source          = "../../modules/monitoring"
  project_name    = var.project_name
  environment     = var.environment
  network_name    = module.network.network_name
  scrape_target   = "${module.compute.backend_container_name}:8000"
  prometheus_port = var.prometheus_port
  depends_on      = [module.network, module.compute]
}
