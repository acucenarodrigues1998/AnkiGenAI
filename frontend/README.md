# Frontend Workspace

Streamlit app for end users to generate Anki decks from images.

- `POST /upload-input-images`
- `POST /jobs`
- `GET /jobs/{job_id}`
- `GET /decks/{job_id}`

## Run locally

From repository root:

```bash
conda create -n ankigenai-ui python=3.11 -y
conda activate ankigenai-ui
pip install -r frontend/requirements.txt
streamlit run frontend/app.py
```

## How to use

1. Set `API Base URL` in the sidebar (CloudFormation output `HttpApiUrl`).
2. Enter target language and deck name.
3. Choose an existing deck from DynamoDB (incremental mode) or create a new deck.
4. Upload one or more image files (`png`, `jpg`, `jpeg`, `webp`, `gif`).
5. Click `Gerar meu deck`.
6. Follow progress in the right panel.
7. Click `Baixar deck` when ready.

The app also supports:
- automatic status refresh
- direct download link
- optional technical panel for debugging/support
- target language selection from currently supported language codes

## Existing decks (DynamoDB)

Decks are loaded through backend API route:

- `GET /decks`
- optional filter: `GET /decks?language=pt-BR`

In the UI sidebar, click `Carregar decks existentes` (with optional language filter enabled).
