variable "project_name" { type = string }
variable "environment" { type = string }
variable "network_name" { type = string }
variable "backend_image" { type = string }
variable "backend_port" { type = number }
variable "env_vars" {
  type    = map(string)
  default = {}
}
