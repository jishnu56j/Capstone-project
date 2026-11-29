terraform {
  required_version = ">= 1.10, < 2.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
  backend "s3" {}
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = "cloud-devops", Environment = var.environment }
  }
}

locals {
  name      = "cloud-devops-${var.environment}"
  namespace = "pipeline"
}

data "aws_partition" "current" {}

resource "aws_ecr_repository" "app" {
  name                 = local.name
  image_tag_mutability = "IMMUTABLE"
  force_delete         = var.allow_registry_destroy
  encryption_configuration {
    encryption_type = "AES256"
  }
}

resource "aws_ecr_lifecycle_policy" "app" {
  repository = aws_ecr_repository.app.name
  policy = jsonencode({ rules = [{
    rulePriority = 1
    description  = "Retain the ten newest SHA-tagged releases"
    selection = {
      tagStatus     = "tagged"
      tagPrefixList = ["sha-"]
      countType     = "imageCountMoreThan"
      countNumber   = 10
    }
    action = { type = "expire" }
  }] })
}

output "repository_url" {
  value = aws_ecr_repository.app.repository_url
}

output "cluster_name" {
  value = aws_eks_cluster.app.name
}

output "github_role_arn" {
  value = aws_iam_role.github.arn
}
