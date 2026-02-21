# AnkiGenAI Frontend

Streamlit interface for the AnkiGenAI portfolio project.  
This app turns the backend pipeline into a simple product experience: upload images, start generation, monitor progress, and download the final deck.

## Portfolio Highlights

- Lightweight product UI connected to a serverless backend
- End-to-end async workflow UX (enqueue -> polling -> completed download)
- Multi-language deck flow with supported language presets
- Optional technical diagnostics panel for debugging API responses

## Features

- Upload one or more image files (`png`, `jpg`, `jpeg`, `webp`, `gif`)
- Create a generation job through backend APIs
- Live status tracking by job id
- Deck retrieval with pre-signed download URL
- Existing deck loading/filtering by language

## API Endpoints Used

- `POST /upload-input-images`
- `POST /jobs`
- `GET /jobs/{job_id}`
- `GET /decks`
- `GET /decks/{job_id}`

## Run Locally

From repository root:

```bash
conda create -n ankigenai-ui python=3.11 -y
conda activate ankigenai-ui
pip install -r frontend/requirements.txt
streamlit run frontend/app.py
```

## Usage

1. Set `API Base URL` in the sidebar (CloudFormation output `HttpApiUrl`).
2. Select target language and enter deck name.
3. Optionally choose an existing deck for incremental workflow.
4. Upload your study images.
5. Click `Generate my deck`.
6. Track progress until completion.
7. Download the generated `.apkg` deck.
