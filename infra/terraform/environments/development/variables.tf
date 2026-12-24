variable "project_name" { type = string }
variable "environment" { type = string }
variable "subnet_cidr" { type = string }
variable "backend_image" { type = string }
variable "backend_port" { type = number }
variable "prometheus_port" { type = number }
variable "backend_env" {
  type    = map(string)
  default = {}
}
