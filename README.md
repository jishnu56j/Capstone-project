# Cloud-Based DevOps CI/CD Pipeline Infrastructure

This project provisions an AWS container platform, builds and scans a stateless HTTP service, promotes the same tested image through staging and production, and monitors the running service.

```mermaid
flowchart LR
  Git[GitHub push or pull request] --> CI[GitHub Actions tests and Docker build]
  CI --> Gates[Gitleaks and Trivy gates]
  Gates --> SBOM[CycloneDX 1.5 SBOM]
  Gates --> Stage[ECR staging and EKS rollout]
  SBOM --> Stage
  Stage --> Prod[ECR production and EKS rollout]
  Stage --> Metrics[Prometheus]
  Prod --> Metrics
  Metrics --> Grafana
  Metrics --> Alertmanager
  IaC[Terraform] --> Stage
  IaC --> Prod
```

The group report specifies Terraform, GitHub Actions, Docker, Gitleaks, Trivy, CycloneDX, Prometheus, Alertmanager and Grafana. It leaves the cloud provider, registry, region and service framework open. This implementation uses AWS EKS, ECR, S3 and a Python standard-library service running on Alpine Linux. The example uses Mumbai (`ap-south-1`). The service is stateless, so it needs no relational database or schema.

| Objective | Implementation |
| --- | --- |
| O1 Infrastructure | `infra/bootstrap` creates versioned encrypted state storage and can register GitHub OIDC. `infra/terraform` creates one isolated environment per state key. |
| O2 Build and test | `.github/workflows/ci-cd.yml` runs on pushes and pull requests targeting `main`. The multi-stage build runs as UID 1001. |
| O3 Security and inventory | Gitleaks scans Git history. Trivy rejects High and Critical image vulnerabilities. The release publishes an immutable SHA tag and attaches the CycloneDX inventory to the image digest. |
| O4 Release and recovery | EKS rolls two replicas with surge 1 and unavailable 0. The release controller verifies the rollout and restores the previous revision when verification fails. |
| O5 Observability | Prometheus discovers ready pods every 15 seconds, retains up to 15 days of data and routes alerts to Alertmanager. Grafana loads the included dashboard. Actions shows pipeline logs, scan artifacts and release digests. |

## Run locally

With Python 3.12 or newer installed, run from the project root.

```shell
python -m unittest discover -s backend -v
python -m unittest discover -s frontend -v
python backend/server.py
python frontend/service.py
```

Open [the reference service](http://localhost:8080), [health](http://localhost:8080/health), or [metrics](http://localhost:8080/metrics). For a standalone readiness failure, start with `READINESS_FAIL=1` in the process environment. `/health` returns HTTP 503 while the flag is enabled.

If Windows reserves port 8080, run `$env:PORT = "18080"` in PowerShell before starting the standalone service and use port 18080 in the browser.

With Docker Desktop running Linux containers or Docker Engine with Compose, make sure host ports 8081 and 8082 are available, then run:

```shell
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

The reference UI is available at [http://localhost:8081](http://localhost:8081), and the backend API health check is at [http://localhost:8082/health](http://localhost:8082/health). The backend remains available to the reference service on the Docker network at `backend:8081`.

If a port is reserved or already in use, set `REFERENCE_PORT`, `BACKEND_PORT`, `GRAFANA_PORT`, `PROMETHEUS_PORT` or `ALERTMANAGER_PORT` before starting Compose and update the corresponding URL below.

- [Grafana](http://localhost:3000) opens the provisioned dashboard with local viewer access.
- [Prometheus targets](http://localhost:9090/targets) shows the reference scrape target.
- [Alertmanager](http://localhost:9093) shows firing alerts. Its default receiver displays alerts in the UI. To also deliver JSON, add a `webhook_configs` entry with your HTTPS receiver URL to `monitoring/alertmanager.yml`, then restart Alertmanager or reapply the Kubernetes overlay.
- Run `python tests/traffic.py http://localhost:8081/ --rate 10 --seconds 20 --minimum 0` to generate demo traffic. Allow at least two scrape intervals for rate panels.
- For the outage demo, run `docker compose stop reference`, wait roughly one minute, and check Alertmanager. Run `docker compose start reference` to recover. Stop the stack with `docker compose down`.

The rollback script tests use a mock Kubernetes command and need Bash. Windows users can use Git Bash.

```bash
bash tests/rollback.sh
kubectl kustomize monitoring
```

## Deploy the UI to Vercel

Vercel hosts the static UI and a small server-side API proxy. The backend remains a separate Docker service on Render; the Vercel browser never receives its API token. Prometheus, Grafana, and Alertmanager are not deployed by this Vercel setup.

1. In Render, create a Docker web service from this repository with root directory `backend` and health check path `/health`. Attach a persistent disk at `/data` (1 GB is sufficient for the demo) and set:
   - `DB_PATH=/data/backend.db`
   - `API_TOKEN` to a newly generated, private random value

   Select a Render plan that supports persistent disks; this may incur a charge. Render supplies the `PORT` variable. Wait for the service to become healthy and copy its HTTPS origin, for example `https://your-service.onrender.com`.

2. In Vercel, import the same GitHub repository and set the root directory to `frontend` and framework preset to **Other**. The build command and output directory are defined in `frontend/vercel.json`. Set these environment variables for the deployment:
   - `BACKEND_API_URL` to the Render HTTPS origin
   - `BACKEND_API_TOKEN` to the exact same private value as Render's `API_TOKEN`

   Redeploy after setting the variables. Vercel routes `/api/*` through its server-side function, which authenticates requests to Render.

3. Open the Vercel deployment URL and verify the backend status and event list. `/health` and `/metrics` are also proxied through Vercel. Keep the token in the provider dashboards only; never commit it to Git.

Generate a token locally in PowerShell, then copy the output into both providers:

```powershell
$bytes = New-Object byte[] 32
$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
$rng.GetBytes($bytes)
[Convert]::ToBase64String($bytes)
$rng.Dispose()
```

## Set up GitHub and AWS

Cloud setup creates billable resources, including two EKS control planes and four EC2 nodes when both environments are running. The commands below use Bash, Terraform 1.10+, AWS CLI v2, kubectl, and AWS credentials with permissions to provision the named resources. Run cloud commands from the project root.

1. Push the source to a GitHub repository on `main`. Protect `main` with review and the `verify` check. Create GitHub environments named `staging` and `production` and restrict both to `main`. Configure a required production reviewer where the repository plan supports environment approvals. Leave the repository variable `ENABLE_CLOUD_DEPLOY` unset while preparing AWS.

   For a fresh project folder, create an empty GitHub repository and replace `OWNER/REPOSITORY` below.

   ```bash
   git init -b main
   git add .
   git commit -m "Add cloud DevOps pipeline project"
   git remote add origin https://github.com/OWNER/REPOSITORY.git
   git push -u origin main
   ```

2. Create the state bucket and GitHub IAM OIDC provider once per AWS account. Pick a globally unique bucket name. If the account already has this provider, pass `-var=create_github_oidc_provider=false` and use the existing provider ARN in the environment variable files. Keep the bootstrap Terraform state in a protected backup.

   ```bash
   export AWS_REGION=ap-south-1
   export STATE_BUCKET=YOUR_UNIQUE_STATE_BUCKET
   terraform -chdir=infra/bootstrap init
   terraform -chdir=infra/bootstrap plan -var="state_bucket=$STATE_BUCKET" -var="region=$AWS_REGION" -out=bootstrap.tfplan
   terraform -chdir=infra/bootstrap apply bootstrap.tfplan
   terraform -chdir=infra/bootstrap output -raw github_oidc_provider_arn
   ```

3. Copy `infra/terraform/environment.example.tfvars` to `staging.tfvars` and `production.tfvars` inside `infra/terraform`. Fill in the GitHub repository with matching case, the OIDC ARN, region and an EKS standard-support Kubernetes version. Set `environment = "production"` in the production file. These values must match the backend keys below. Run for staging, then set `target=production` and repeat.

   ```bash
   target=staging
   export TF_DATA_DIR="$PWD/infra/terraform/.terraform/$target"
   terraform -chdir=infra/terraform init -reconfigure \
     -backend-config="bucket=$STATE_BUCKET" \
     -backend-config="key=environments/$target/terraform.tfstate" \
     -backend-config="region=$AWS_REGION" \
     -backend-config="encrypt=true" -backend-config="use_lockfile=true"
   terraform -chdir=infra/terraform plan -var-file="$target.tfvars" -out="$target.tfplan"
   terraform -chdir=infra/terraform apply "$target.tfplan"
   terraform -chdir=infra/terraform output
   ```

   The bootstrap bucket expires older noncurrent state versions after the S3 lifecycle delay, retaining the latest 19 noncurrent versions plus the current version. Each environment has separate VPC, cluster, registry and role resources. This lab configuration uses public node subnets for outbound connectivity and the AWS-authenticated public EKS API for GitHub-hosted runners. Application and monitoring services use internal addresses. For a public demo, expose the application through an independently configured TLS ingress.

4. Using the AWS identity that created the cluster, install namespace access and monitoring in each environment. This command prompts for a Grafana password and keeps it out of Git.

   ```bash
   cluster=$(terraform -chdir=infra/terraform output -raw cluster_name)
   aws eks update-kubeconfig --region "$AWS_REGION" --name "$cluster"
   kubectl apply -f deploy/bootstrap.yml
   read -rsp 'Grafana admin password: ' grafana_password; echo
   printf '%s' "$grafana_password" | kubectl -n pipeline create secret generic grafana-admin \
     --from-file=password=/dev/stdin --dry-run=client -o yaml | kubectl apply -f -
   unset grafana_password
   kubectl apply -k monitoring
   ```

5. Set these **environment variables in GitHub Actions**, separately for staging and production.

   | Variable | Value |
   | --- | --- |
   | `AWS_REGION` | The region selected above |
   | `AWS_ROLE_ARN` | Terraform output `github_role_arn` |
   | `REPOSITORY_URL` | Terraform output `repository_url` |
   | `CLUSTER_NAME` | Terraform output `cluster_name` |
   | `KUBECTL_VERSION` | An exact kubectl release such as `v1.34.1`, with the same minor version as the cluster |

6. Set GitHub repository variable `ENABLE_CLOUD_DEPLOY=true`. Run **CI and release** on `main` or push a new reviewed commit. Approve production after staging succeeds. The job publishes the same tested image to both registries. The first release creates the Deployment and has no prior revision to restore. Subsequent releases use the existing manifests and change the image digest. Apply changes to `deploy/app.yml` explicitly with an administrator, replacing `IMAGE_REFERENCE` with the current digest.

   Open the cloud dashboard with `kubectl -n pipeline port-forward svc/grafana 3000:3000` and sign in with the configured `admin` password. For service browsing use `kubectl -n pipeline port-forward svc/reference 8080:8080`. Port forwarding selects a pod, so use the ClusterIP service from inside the cluster for rollout availability measurements.

## College demonstration and acceptance checks

1. Open the Actions run. Show the unit tests, Docker health check, Gitleaks gate, Trivy report, SBOM and deployed digest. Run the workflow after a small reviewed change to the landing page to show the commit SHA change in the health response.
2. In staging, confirm the current kube context and run a readiness failure drill. The command creates an unready revision and verifies restoration of the previous healthy one. Do this between releases.

   ```bash
   kubectl config current-context
   current=$(kubectl -n pipeline get deploy reference -o jsonpath='{.spec.template.spec.containers[0].image}')
   bash deploy/rollback-check.sh pipeline "$current" staging-drill
   kubectl -n pipeline get deployment,pods
   ```

3. In another staging terminal, generate traffic through the in-cluster Service during a release or readiness drill. Save the actual measured availability and the controller's elapsed time. The report's thresholds are at least 99.9% at 50 RPS and rollback within 60 seconds.

   ```bash
   kubectl -n pipeline run traffic-check -i --rm --restart=Never --image=python:3.14-alpine \
     --command -- python - http://reference:8080/ --seconds 75 --rate 50 --minimum 99.9 < tests/traffic.py
   ```

4. Show Grafana request rates and ready scrape targets. For an alert demonstration use the local outage exercise or an authorized staging outage test.
5. Record Terraform plan and post-apply drift results, Actions run IDs and durations, digests, reports, and rollback and traffic measurements. The report also calls for a release lead time of at most ten minutes and at least 98% success across 30 clean runs. Evaluate those using real runs, including a clear decision on whether manual production approval time is counted.

## Cleanup and recovery

Disable cloud deployment before teardown. In each Kubernetes context run `kubectl delete -k monitoring` to release the monitoring storage and confirm the EBS volume was deleted. Reinitialize Terraform against the correct state key and inspect a destroy plan for that environment. ECR deletion requires an empty repository. Archive evidence first, then either empty the repositories or explicitly enable `allow_registry_destroy` for the destroy operation. Preserve the shared state bucket and account-level OIDC provider while environments still depend on them. Rebuild by reapplying the environment, namespace access and monitoring, then running the release workflow.

ECR retains the ten newest SHA-tagged releases and removes associated OCI reference artifacts after their subject images expire. A normal workflow retry uses the original scanned release artifact. If an immutable SHA tag already exists but the newly built image differs, the workflow stops. Use the original artifact or a new commit to publish a changed image.

Cloud acceptance evidence must come from an actual provisioned environment and GitHub Actions run. The mock rollback test verifies controller decisions and exit codes, while the live drill measures Kubernetes recovery.
