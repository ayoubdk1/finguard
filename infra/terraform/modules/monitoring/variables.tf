variable "project_name" { type = string }
variable "environment" { type = string }
variable "network_name" { type = string }
variable "scrape_target" { type = string }
variable "prometheus_port" { type = number }
variable "prometheus_image" {
  type    = string
  default = "prom/prometheus:v2.54.1"
}
