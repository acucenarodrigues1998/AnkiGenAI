# AnkiGenAI

AnkiGenAI is a portfolio project focused on building an end-to-end, cloud-native pipeline that transforms image-based study material into downloadable Anki decks (`.apkg`).

## What This Project Demonstrates

- Serverless system design on AWS (API Gateway, Lambda, SQS, DynamoDB, S3, Bedrock, Polly)
- Event-driven orchestration for asynchronous processing
- AI-assisted content generation for language learning cards
- Practical CI/CD with GitHub Actions and infrastructure as code (CloudFormation)
- Product-facing UI with Streamlit for upload, job tracking, and deck download

## Architecture at a Glance

`Frontend (Streamlit) -> API Gateway -> Event Controller -> SQS -> Lambda Processing Chain -> S3 + DynamoDB -> Download API`

Processing chain:
`notes_cards_generation -> image_download -> audio_generation -> apkg_generation`

## Monorepo Structure

- `backend/` AWS serverless backend, IaC templates, and deployment scripts
- `frontend/` Streamlit web app for user interaction
- `.github/workflows/` CI/CD pipelines for infrastructure and Lambda image deployment

## Where to Start

- Backend setup and API details: `backend/README.md`
- Frontend setup and usage: `frontend/README.md`

## Why This Exists

This repository is intentionally built as a portfolio case study: not just model calls, but a production-style architecture with clear separation of concerns, asynchronous job handling, and deployable cloud infrastructure.
