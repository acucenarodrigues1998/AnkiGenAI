# AnkiGenAI (Template Base)

AWS-based serverless template for Anki deck generation pipelines using Lambda container images.

This README assumes commands are executed from the `backend/` directory.

Current orchestration flow uses direct Lambda chaining:
`event_controller -> notes_cards_generation -> image_download -> audio_generation -> apkg_generation`.

## Overview

This repository is the initial base for the AnkiGenAI architecture. It provisions Lambda functions, ECR repositories, and IAM via CloudFormation, and deploys function images via GitHub Actions.

Current processing functions are named to match the first Anki pipeline stages:
- `notes_cards_generation`
- `image_download`
- `audio_generation`
- `apkg_generation`

Current API handlers:
- `event_controller`
- `upload_input_images`
- `get_deck_download`
- `get_job_status`

## Project Structure

- `src/` - Lambda source code
  - `processing/`
    - `notes_cards_generation/`
    - `image_download/`
    - `audio_generation/`
    - `apkg_generation/`
  - `api_gateway/`
    - `event_controller/`
    - `upload_input_images/`
    - `get_deck_download/`
    - `get_job_status/`
- `infra/` - CloudFormation templates
- `scripts/` - Deployment scripts
- `../.github/workflows/` - CI/CD workflow (repo root)

## Prerequisites

- AWS CLI configured with appropriate permissions
- Docker installed and running
- PowerShell (for deployment scripts)
- Python (for local development)

## Manual Deployment Steps

1. **Deploy IAM Role**
   ```bash
   aws cloudformation deploy \
     --template-file infra/cfn-lambdas-iam-role.yml \
     --stack-name ankigenai-lambda-iam-role \
     --region us-east-1 \
     --capabilities CAPABILITY_NAMED_IAM
   ```

2. **Deploy ECR Repositories**
   ```bash
   aws cloudformation deploy \
     --template-file infra/cfn-ecr-repositories.yml \
     --stack-name ankigenai-lambda-ecr-repositories \
     --region us-east-1
   ```

3. **Build and push Docker images**
   ```powershell
   cd scripts
   .\build-and-push-images.ps1
   ```

4. **Deploy Lambda Functions**
   ```bash
   aws cloudformation deploy \
     --template-file infra/cfn-lambda-functions.yml \
    --stack-name ankigenai-lambda-functions \
    --region us-east-1
  ```

## Deck Download API

After deployment, the CloudFormation output `GetDeckDownloadFunctionUrlEndpoint` exposes a public HTTP endpoint.

- Check status: `GET <url>?job_id=<job_id>`
- Generate pre-signed download URL: `GET <url>?job_id=<job_id>&expires_in=3600`
- Direct redirect to file download: `GET <url>?job_id=<job_id>&redirect=true`

## Job Status API

After deployment, the CloudFormation output `GetJobStatusFunctionUrlEndpoint` exposes a public HTTP endpoint.

- Check if processing is finished: `GET <url>?job_id=<job_id>`
- Response includes `status`, `current_stage` and `is_finished` (`true` when status is `COMPLETED`, `FAILED` or `CANCELLED`)
