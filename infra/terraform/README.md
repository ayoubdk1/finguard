# FinGuard Terraform Infrastructure

Separates infrastructure provisioning from application code using reusable modules (`modules/network`, `modules/compute`, `modules/monitoring`) and environment roots (`environments/development`, `environments/staging`).

## Dependency Graph
`module.network` -> `module.compute` -> `module.monitoring` (wired via module outputs and explicit `depends_on`).

## Validate
- `terraform -chdir=infra/terraform/environments/development init -backend=false`
- `terraform -chdir=infra/terraform/environments/development validate`
- `terraform -chdir=infra/terraform/environments/staging init -backend=false`
- `terraform -chdir=infra/terraform/environments/staging validate`

## Notes
- Never commit `.terraform/`, `*.tfstate*`, or secret `.tfvars` files.
- Modules stay environment-agnostic; pass all env-specific values through `terraform.tfvars`.
