# AnkiGenAI (Template Base)

AWS-based serverless template for Anki deck generation pipelines using Lambda container images.

This README assumes commands are executed from the `backend/` directory.

Current orchestration flow uses API Gateway + SQS + Lambda chaining:
`API Gateway -> event_controller -> SQS -> notes_cards_generation -> image_download -> audio_generation -> apkg_generation`.

## Overview

This repository is the initial base for the AnkiGenAI architecture. It provisions Lambda functions, API Gateway, SQS queues, ECR repositories, and IAM via CloudFormation, and deploys function images via GitHub Actions.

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

## GitHub Actions IAM Policy Update

If workflows fail with IAM permission errors, update the `github-actions` IAM user policy using `infra/github-actions-iam-policy.json`.

1. Replace `ACCOUNT_ID` in `infra/github-actions-iam-policy.json` with your AWS account id.
2. Run:
   ```bash
   aws iam create-policy-version \
     --policy-arn arn:aws:iam::<ACCOUNT_ID>:policy/github-actions-ankigenai-deploy \
     --policy-document file://infra/github-actions-iam-policy.json \
     --set-as-default
   ```
3. If the policy does not exist yet, create and attach it:
   ```bash
   aws iam create-policy \
     --policy-name github-actions-ankigenai-deploy \
     --policy-document file://infra/github-actions-iam-policy.json

   aws iam attach-user-policy \
     --user-name github-actions \
     --policy-arn arn:aws:iam::<ACCOUNT_ID>:policy/github-actions-ankigenai-deploy
   ```

## Deck Download API

After deployment, the CloudFormation output `HttpApiUrl` exposes the API Gateway base URL.

- List existing decks (optional language filter): `GET <HttpApiUrl>/decks` and `GET <HttpApiUrl>/decks?language=en-US`
- Check status/download info: `GET <HttpApiUrl>/decks/<job_id>`
- Generate pre-signed download URL: `GET <HttpApiUrl>/decks/<job_id>?expires_in=3600`
- Direct redirect to file download: `GET <HttpApiUrl>/decks/<job_id>?redirect=true`

## Job Status API

After deployment, use `GET <HttpApiUrl>/jobs/<job_id>`.

- Response includes `status`, `current_stage` and `is_finished` (`true` when status is `COMPLETED`, `FAILED` or `CANCELLED`)

## Upload + Enqueue APIs

- Upload images: `POST <HttpApiUrl>/upload-input-images`
- Enqueue processing job: `POST <HttpApiUrl>/jobs`

The stack also creates `JobsQueueUrl` and `JobsDeadLetterQueueUrl` outputs for SQS.
