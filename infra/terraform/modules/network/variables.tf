variable "project_name" { type = string }
variable "environment" { type = string }
variable "subnet_cidr" { type = string }
variable "internal" {
  type    = bool
  default = false
}
