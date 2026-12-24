project_name    = "finguard"
environment     = "staging"
subnet_cidr     = "172.30.20.0/24"
backend_image   = "ghcr.io/ayoubdk1/finguard-backend:latest"
backend_port    = 8002
prometheus_port = 9092
backend_env     = { APP_ENV = "staging" }
