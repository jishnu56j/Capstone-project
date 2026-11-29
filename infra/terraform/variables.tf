variable "region" {
  type    = string
  default = "ap-south-1"
}

variable "environment" {
  type = string
  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "Use staging or production."
  }
}

variable "github_repository" {
  type        = string
  description = "GitHub owner/repository (case must match the GitHub OIDC subject)."
}

variable "github_oidc_provider_arn" {
  type        = string
  description = "Account-level IAM OIDC provider ARN for token.actions.githubusercontent.com."
}

variable "allow_registry_destroy" {
  type    = bool
  default = false
}

variable "kubernetes_version" {
  type        = string
  description = "Select an EKS standard-support version available in the chosen AWS region."
}
