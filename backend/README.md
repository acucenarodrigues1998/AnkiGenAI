# AnkiGenAI Backend

Backend for the AnkiGenAI portfolio project.  
Built as an AWS serverless, event-driven pipeline that receives uploaded images and returns a generated Anki deck.

## Portfolio Highlights

- Event-driven orchestration with `API Gateway + SQS + Lambda chaining`
- AI-generated learning content (Amazon Bedrock)
- Multilingual audio synthesis (Amazon Polly)
- Async job tracking with DynamoDB
- Artifact management and deck delivery with S3 pre-signed URLs
- Reproducible cloud setup with CloudFormation and GitHub Actions

## Processing Flow

`API Gateway -> event_controller -> SQS -> notes_cards_generation -> image_download -> audio_generation -> apkg_generation`

### API Lambdas

- `event_controller`: accepts generation requests and enqueues jobs
- `upload_input_images`: receives base64 images and stores them in S3
- `get_job_status`: exposes status and current stage for a job
- `get_deck_download`: returns deck metadata/download URL

### Processing Lambdas

- `notes_cards_generation`: extracts study content from images and builds card payload
- `image_download`: enriches cards with image assets
- `audio_generation`: generates card audio via Polly
- `apkg_generation`: builds the final `.apkg` package

## Tech Stack

- AWS Lambda (container images)
- Amazon API Gateway (HTTP API)
- Amazon SQS (+ DLQ)
- Amazon DynamoDB
- Amazon S3
- Amazon Bedrock
- Amazon Polly
- AWS CloudFormation
- GitHub Actions

## Project Layout

- `src/processing/` pipeline stages
- `src/api_gateway/` API handlers
- `infra/` CloudFormation templates
- `scripts/` deployment/build scripts

## Prerequisites

- AWS CLI configured with permissions to deploy CloudFormation/IAM/Lambda/S3/SQS/DynamoDB
- Docker
- PowerShell (for provided image build script)
- Python 3.11+ (local development)

## Manual Deployment (from `backend/`)

1. Deploy IAM role
```bash
aws cloudformation deploy \
  --template-file infra/cfn-lambdas-iam-role.yml \
  --stack-name ankigenai-lambda-iam-role \
  --region us-east-1 \
  --capabilities CAPABILITY_NAMED_IAM
```

2. Deploy ECR repositories
```bash
aws cloudformation deploy \
  --template-file infra/cfn-ecr-repositories.yml \
  --stack-name ankigenai-lambda-ecr-repositories \
  --region us-east-1
```

3. Build and push Lambda images
```powershell
cd scripts
.\build-and-push-images.ps1
```

4. Deploy Lambda and API stack
```bash
aws cloudformation deploy \
  --template-file infra/cfn-lambda-functions.yml \
  --stack-name ankigenai-lambda-functions \
  --region us-east-1
```

## API Summary

Assume `BASE_URL = <HttpApiUrl>` from CloudFormation outputs.

- `POST {BASE_URL}/upload-input-images`
- `POST {BASE_URL}/jobs`
- `GET {BASE_URL}/jobs/{job_id}`
- `GET {BASE_URL}/decks`
- `GET {BASE_URL}/decks?language=en-US`
- `GET {BASE_URL}/decks/{job_id}`
- `GET {BASE_URL}/decks/{job_id}?expires_in=3600`
- `GET {BASE_URL}/decks/{job_id}?redirect=true`

## CI/CD Notes

- `.github/workflows/deploy-ankigenai-infra.yml` provisions/updates infrastructure
- `.github/workflows/deploy-ankigenai-lambdas.yml` updates Lambda code via container images
- IAM policy template for GitHub Actions is available in `infra/github-actions-iam-policy.json`
