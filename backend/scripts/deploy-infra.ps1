$ErrorActionPreference = "Stop"
$REGION = "us-east-1"
$IAM_STACK_NAME = "ankigenai-lambda-iam-role"
$ECR_STACK_NAME = "ankigenai-lambda-ecr-repositories"
$LAMBDA_STACK_NAME = "ankigenai-lambda-functions"

Write-Host "=== Starting Infrastructure Deployment ==="

# Step 1: Deploy IAM Role
Write-Host "`n--- Step 1: Deploying IAM Role ---"
aws cloudformation deploy `
    --template-file ../infra/cfn-lambdas-iam-role.yml `
    --stack-name $IAM_STACK_NAME `
    --region $REGION `
    --capabilities CAPABILITY_NAMED_IAM `
    --no-fail-on-empty-changeset

Write-Host "IAM Role deployed"

# Step 2: Deploy ECR Repositories
Write-Host "`n--- Step 2: Deploying ECR Repositories ---"
aws cloudformation deploy `
    --template-file ../infra/cfn-ecr-repositories.yml `
    --stack-name $ECR_STACK_NAME `
    --region $REGION `
    --no-fail-on-empty-changeset

Write-Host "ECR Repositories deployed"

# Step 3: Build and Push Docker Images
Write-Host "`n--- Step 3: Building and Pushing Docker Images ---"
& "$PSScriptRoot\build-and-push-images.ps1"

Write-Host "Docker images pushed"

# Step 4: Deploy Lambda Functions
Write-Host "`n--- Step 4: Deploying Lambda Functions ---"
aws cloudformation deploy `
    --template-file ../infra/cfn-lambda-functions.yml `
    --stack-name $LAMBDA_STACK_NAME `
    --region $REGION `
    --no-fail-on-empty-changeset

Write-Host "Lambda Functions deployed"

Write-Host "`n=== Infrastructure Deployment Complete ==="
Write-Host "IAM Stack: $IAM_STACK_NAME"
Write-Host "ECR Stack: $ECR_STACK_NAME"
Write-Host "Lambda Stack: $LAMBDA_STACK_NAME"
