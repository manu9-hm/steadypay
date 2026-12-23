#!/usr/bin/env bash
# Apply the whole stack to a mock of the AWS API (moto), then inspect the result.
# This proves the configuration is complete and wired up correctly. It does not prove that
# AWS would accept every value or start every service: only a real apply does that.
#
#   infra/terraform/tests/apply_to_mock_aws.sh staging|prod     (needs: pip install 'moto[server]' boto3)
set -euo pipefail

env=${1:?staging or prod}
tf=${TF:-terraform}
port=${PORT:-5555}
src=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)

# Without this moto knows none of the policies that AWS itself provides
MOTO_IAM_LOAD_MANAGED_POLICIES=true python3 "$src/tests/mock_aws.py" "$port" >"$work/moto.log" 2>&1 &
moto=$!
trap 'kill $moto 2>/dev/null || true; rm -rf "$work"' EXIT

cp -r "$src"/*.tf "$src/modules" "$src/envs" "$work"
cat >"$work/mock_override.tf" <<'TF'
terraform {
  backend "local" {}
}
provider "aws" {
  s3_use_path_style = true
}
TF

# A name and not an address: one S3 API puts the account id in front of it
export AWS_ENDPOINT_URL=http://localhost:$port
export AWS_ACCESS_KEY_ID=mock AWS_SECRET_ACCESS_KEY=mock AWS_DEFAULT_REGION=ap-south-1
unset AWS_PROFILE AWS_SESSION_TOKEN

for _ in $(seq 60); do curl -sf "$AWS_ENDPOINT_URL/moto-api/" >/dev/null && break; sleep 1; done
curl -sf "$AWS_ENDPOINT_URL/moto-api/" >/dev/null || { cat "$work/moto.log"; exit 1; }

cd "$work"
$tf init -input=false -no-color >/dev/null
$tf apply -auto-approve -input=false -no-color -var-file="envs/$env.tfvars" \
  -var jenkins_ami_id=ami-785db401 | grep -E '^Apply complete|^Outputs' || exit 1
python3 "$src/tests/check_aws.py" "$env"
