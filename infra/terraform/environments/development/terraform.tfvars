project_name    = "finguard"
environment     = "dev"
subnet_cidr     = "172.30.10.0/24"
backend_image   = "finguard-backend:latest"
backend_port    = 8001
prometheus_port = 9091
backend_env     = { APP_ENV = "development" }
