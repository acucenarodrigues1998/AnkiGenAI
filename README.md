# AnkiGenAI Monorepo

This repository is split into frontend and backend:

- `backend/`: AWS serverless backend (Lambda, CloudFormation, scripts, notebooks)
- `frontend/`: frontend application workspace

## Structure

- `backend/src/` - Lambda source code
- `backend/infra/` - CloudFormation templates
- `backend/scripts/` - deployment/build scripts
- `backend/README.md` - backend setup and API details
- `frontend/src/` - frontend app source (initial scaffold)
- `frontend/public/` - frontend static files (initial scaffold)

## Next Steps

1. Build the frontend app inside `frontend/` (React/Next/Vue, etc.).
2. Keep all AWS backend changes inside `backend/`.
3. Use the backend deployment guide in `backend/README.md`.

## CI/CD Workflows

- `.github/workflows/deploy-ankigenai-infra.yml`: provisions backend infrastructure (IAM, ECR, Lambda stack) and pushes images.
- `.github/workflows/deploy-ankigenai-lambdas.yml`: updates Lambda code from container images for changed functions.
