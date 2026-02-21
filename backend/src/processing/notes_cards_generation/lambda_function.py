import json
import mimetypes
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import boto3

dynamodb = boto3.resource("dynamodb")
lambda_client = boto3.client("lambda")
s3 = boto3.client("s3")
brt = boto3.client("bedrock-runtime")

JOBS_TABLE_NAME = os.environ.get("JOBS_TABLE_NAME", "anki_jobs")
JOBS_PK_NAME = os.environ.get("JOBS_PK_NAME", "job_id")
NEXT_FUNCTION_NAME = os.environ.get("NEXT_FUNCTION_NAME", "image_download")
INPUT_BUCKET_NAME = os.environ.get("INPUT_BUCKET_NAME", "ankigenai-artifacts-bucket")
MODEL_ID = os.environ.get("BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-4-5-20250929-v1:0")
MAX_TOKENS = int(os.environ.get("BEDROCK_MAX_TOKENS", "50000"))
CURRENT_STAGE = "NOTES_CARDS_GENERATION"

OUTPUT_MODEL = """
{
  "target_language": "string",
  "language_code": "string",
  "themes": [
    {
      "theme_name": "string",
      "cards": [
        {
          "sentence": "string",
          "translation": "string",
          "audio_text": "string",
          "image_search_query": "string"
        }
      ]
    }
  ]
}
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _response(status_code: int, payload: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload),
    }


def _extract_payload(event: dict) -> dict:
    if isinstance(event, dict) and isinstance(event.get("Records"), list) and event["Records"]:
        first = event["Records"][0]
        if first.get("eventSource") == "aws:sqs" and isinstance(first.get("body"), str):
            return json.loads(first["body"])
    if isinstance(event, dict) and isinstance(event.get("body"), str):
        return json.loads(event["body"])
    return event


def _update_job(job_id: str, *, status: str, error_message: str = "") -> None:
    dynamodb.Table(JOBS_TABLE_NAME).update_item(
        Key={JOBS_PK_NAME: job_id},
        UpdateExpression="SET #status = :status, current_stage = :stage, updated_at = :updated_at, error_message = :error",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={
            ":status": status,
            ":stage": CURRENT_STAGE,
            ":updated_at": _now_iso(),
            ":error": error_message,
        },
    )


def _download_images_from_s3_prefix(*, bucket: str, prefix: str, local_dir: str) -> str:
    local = Path(local_dir)
    local.mkdir(parents=True, exist_ok=True)

    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            key = obj.get("Key", "")
            if not key or key.endswith("/"):
                continue
            suffix = Path(key).suffix.lower()
            if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
                continue
            target = local / Path(key).name
            s3.download_file(bucket, key, str(target))

    return str(local)


def text_to_json(model_text: str) -> Dict[str, Any]:
    s = (model_text or "").strip()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        pass

    m = re.search(r"\{.*\}", s, flags=re.DOTALL)
    if m:
        return json.loads(m.group(0))

    raise ValueError("Nao foi possivel converter o texto do modelo em JSON valido.")


def extract_from_images_folder_converse(
    images_dir: str,
    prompt: str,
    model_id: str = MODEL_ID,
    max_tokens: int = MAX_TOKENS,
):
    images_dir_path = Path(images_dir)
    if not images_dir_path.exists() or not images_dir_path.is_dir():
        raise ValueError("images_dir precisa ser uma pasta valida")

    content_blocks = []
    image_paths = sorted(
        p
        for p in images_dir_path.iterdir()
        if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif"}
    )

    if not image_paths:
        raise ValueError("Nenhuma imagem valida encontrada na pasta")

    for p in image_paths:
        mime, _ = mimetypes.guess_type(p.name)
        fmt = (mime.split("/")[-1] if mime else "jpeg")
        content_blocks.append(
            {
                "image": {
                    "format": fmt,
                    "source": {"bytes": p.read_bytes()},
                }
            }
        )

    content_blocks.append({"text": prompt})

    resp = brt.converse(
        modelId=model_id,
        messages=[{"role": "user", "content": content_blocks}],
        inferenceConfig={"maxTokens": max_tokens, "temperature": 0},
    )

    blocks = resp["output"]["message"]["content"]
    text = "".join(b.get("text", "") for b in blocks)
    return text, resp


def gen_prompt(output_model: str) -> str:
    return f"""You are an Anki sentence card generator focused exclusively on natural sentence acquisition.

Your task is to generate high-quality sentence-based Anki cards using only the content extracted from the provided image(s).

━━━━━━━━━━━━━━━━━━
1) LANGUAGE & LEVEL INFERENCE
━━━━━━━━━━━━━━━━━━

From the extracted image text, automatically infer:
- The target_language
- The language_code (BCP-47, e.g., "en-US", "en-GB", "pt-BR", "pt-PT", "es-ES", "es-MX")
- The general difficulty level
- The main study themes

Rules for language_code:
- If a regional variant is clearly identifiable, use it.
- If not identifiable, use the best default for that language (e.g., English→en-US, Portuguese→pt-BR, Spanish→es-ES, French→fr-FR).

━━━━━━━━━━━━━━━━━━
2) THEMATIC GROUPING
━━━━━━━━━━━━━━━━━━

Group the content into clear themes.

For EACH theme:
- Generate between 5 and 10 sentences (inclusive).
- The maximum number of accepted cards is 30.
- You have full freedom to select or create only the best sentences for learning.
- Do NOT try to be exhaustive.
- Prefer high-quality, representative, natural sentences over quantity.

Sentence quality rules:
- Sound native and realistic (not robotic, not textbook-y).
- Represent the core vocabulary and typical situations of the theme.
- Include meaningful variation (at least: statement + question OR negation).
- Avoid near-duplicates and trivial rephrasings.
- Keep sentences short to medium length unless the theme requires longer ones.

Do NOT:
- Explain grammar
- Label grammar
- Separate vocabulary and grammar
- Provide rules
- Provide meta commentary


━━━━━━━━━━━━━━━━━━
3) CARD STRUCTURE
━━━━━━━━━━━━━━━━━━

Each sentence becomes ONE card.

Front of the card:
- Sentence (target language)
- Image (generated later from image_search_query)
- Audio (generated later from audio_text)

Back of the card:
- Same sentence
- Same image
- Same audio
- Portuguese natural translation

━━━━━━━━━━━━━━━━━━
4) IMAGE SEARCH QUERY
━━━━━━━━━━━━━━━━━━

For EACH sentence, generate:
- A short descriptive search query (2–6 words)
- In the TARGET LANGUAGE
- Representing the core visual meaning of the sentence

The query must retrieve a clear, concrete image.

━━━━━━━━━━━━━━━━━━
5) OUTPUT RULES
━━━━━━━━━━━━━━━━━━

- Each theme MUST have 5–10 cards.
- Each deck MUST have at maximum 30 cards.
- Only generate strong, meaningful sentences
- No duplicates
- No explanations
- No markdown
- Output JSON only

Schema:

{output_model}

Now generate the sentence-based Anki cards.
"""


def lambda_handler(event, context):
    job_id = ""
    try:
        payload = _extract_payload(event)
        if not isinstance(payload, dict):
            return _response(400, {"error": "Invalid payload"})

        job_id = payload.get("job_id", "")
        language = payload.get("language", "")
        deck_name = payload.get("deck_name", "")
        image_folder_key = payload.get("image_folder_key", "")
        if not job_id:
            return _response(400, {"error": "Missing required field: job_id"})
        if not language or not deck_name or not image_folder_key:
            return _response(400, {"error": "Missing required fields: language, deck_name, image_folder_key"})

        _update_job(job_id, status="PROCESSING")

        images_dir = _download_images_from_s3_prefix(
            bucket=INPUT_BUCKET_NAME,
            prefix=image_folder_key,
            local_dir=f"/tmp/{job_id}/images",
        )
        prompt = gen_prompt(output_model=OUTPUT_MODEL)
        model_text, _ = extract_from_images_folder_converse(images_dir=images_dir, prompt=prompt)
        model_payload = text_to_json(model_text)

        themes = model_payload.get("themes", [])
        if not isinstance(themes, list):
            raise ValueError("Campo themes invalido no retorno do modelo")

        generated_cards = 0
        for theme in themes:
            if not isinstance(theme, dict):
                continue
            theme_cards = theme.get("cards", [])
            if isinstance(theme_cards, list):
                generated_cards += len([c for c in theme_cards if isinstance(c, dict)])
        if generated_cards == 0:
            raise ValueError("Nenhum card valido foi gerado pelo modelo")

        next_payload = dict(payload)
        next_payload["study_focus"] = payload.get("study_focus") or deck_name
        next_payload["language_code"] = (
            model_payload.get("language_code")
            or payload.get("language_code")
            or payload.get("target_language")
            or language
        )
        next_payload["target_language"] = (
            model_payload.get("target_language")
            or model_payload.get("language_code")
            or payload.get("target_language")
            or language
        )
        next_payload["themes"] = themes

        lambda_client.invoke(
            FunctionName=NEXT_FUNCTION_NAME,
            InvocationType="Event",
            Payload=json.dumps(next_payload).encode("utf-8"),
        )

        return _response(
            202,
            {
                "job_id": job_id,
                "status": "PROCESSING",
                "current_stage": CURRENT_STAGE,
                "cards_count": generated_cards,
            },
        )
    except Exception as exc:
        if job_id:
            _update_job(job_id, status="FAILED", error_message=str(exc))
        return _response(500, {"error": "Failed in notes_cards_generation", "details": str(exc)})
