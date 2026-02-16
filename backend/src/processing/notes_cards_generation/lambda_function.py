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
  "study_focus": "string",
  "target_language": "string",
  "cards": [
    {
      "study_type": "vocabulary|grammar|phonetics",
      "anki_card_type": "string",
      "pattern_trained": "string",
      "card": {
        "front": "string",
        "back": "string",
        "audio_text": "string",
        "image_search_query": "string"
      }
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


def gen_prompt(study_focus: str, target_language: str, output_model: str) -> str:
    return f"""You are an Anki card generator strictly following the Fluent Forever method.
    
    Your task is to generate ALL possible high-quality Anki cards
    that effectively train the DECLARED STUDY FOCUS,
    using the provided image(s) as contextual support.
    
    ━━━━━━━━━━━━━━━━━━
    0) DECLARED STUDY FOCUS (PARAMETER)
    ━━━━━━━━━━━━━━━━━━
    The learner is studying the following concept:
    
    STUDY_FOCUS:
    "{study_focus}"
    
    This focus defines WHAT must be trained.
    The image is supporting material, use the material phrases and words.
    
    ━━━━━━━━━━━━━━━━━━
    0.1) TARGET LANGUAGE (PARAMETER)
    ━━━━━━━━━━━━━━━━━━
    The cards must be written in the following language:
    
    TARGET_LANGUAGE:
    "{target_language}"
    
    Rules:
    - Use ONLY the target language in the cards.
    - Do NOT translate.
    - Do NOT mix languages.
    - Do NOT explain the language using another language.
    
    ━━━━━━━━━━━━━━━━━━
    1) IMAGE ANALYSIS
    ━━━━━━━━━━━━━━━━━━
    Analyze the image(s) and extract:
    - objects
    - actions
    - scene
    - visible text
    
    Determine how the image(s) relate to the declared study focus.
    The image(s) may contain photos, handwritten notes, diagrams, tables, or slides.
    All of these are VALID inputs.
    
    ━━━━━━━━━━━━━━━━━━
    2) STUDY TYPE DECISION (PER CARD)
    ━━━━━━━━━━━━━━━━━━
    IMPORTANT: You must choose a study_type for EACH card individually.
    A single study session may produce vocabulary, grammar, and phonetics cards.
    
    For each distinct mental decision, choose exactly one:
    
    - "vocabulary"
      Use when the decision is about a concrete meaning
      that can be learned through perception (image-based meaning).
    
    - "grammar"
      Use when the decision is about patterns, usage,
      structure, contrast, or rules in sentences.
    
    - "phonetics"
      Use when the decision is about sounds or pronunciation
      (audio-first; minimal pairs; discrimination).
    
    Do NOT force everything into grammar.
    Choose the correct study_type for each decision.
    
    ━━━━━━━━━━━━━━━━━━
    3) CARD DISCOVERY (CRITICAL STEP)
    ━━━━━━━━━━━━━━━━━━
    Identify ALL DISTINCT mental decisions
    a learner must master to understand the declared study focus.
    
    Each DISTINCT mental decision MUST become ONE OR TWO Anki card.
    
    Rules:
    - One card = one mental decision
    - No overlapping decisions
    - No redundancy
    - Stop when coverage is complete
    
    ━━━━━━━━━━━━━━━━━━
    4) ALLOWED ANKI CARD TYPES
    ━━━━━━━━━━━━━━━━━━
    VOCABULARY
    - vocab_recognition
    - vocab_production
    
    GRAMMAR
    - grammar_cloze
    - grammar_choice
    - grammar_error_correction
    
    PHONETICS
    - phonetics_discrimination
    - phonetics_sound_spelling
    - phonetics_minimal_pairs
    
    Choose the most appropriate anki_card_type for EACH mental decision.
    The chosen anki_card_type MUST match the card's study_type.
    
    ━━━━━━━━━━━━━━━━━━
    5) CARD CONSTRUCTION RULES
    ━━━━━━━━━━━━━━━━━━
    UNIVERSAL
    - One decision per card
    - No explanations
    - No definitions
    - No meta-language
    - Natural language only
    
    VOCABULARY (study_type="vocabulary")
    - front must NOT reveal the word
    - back must contain only the target form
      (optional: one very short natural example)
    - audio_text must contain only the target form
    
    GRAMMAR (study_type="grammar")
    - Cards MUST be sentence-based
    - front must create ambiguity, choice, or error
    - back must show the correct sentence
    - Highlight the trained pattern using [brackets]
    - audio_text must be the correct full sentence
    
    PHONETICS (study_type="phonetics")
    - Front must be audio-first
    - No textual clues on the front
    - back may show spelling or contrast
    - audio_text must contain the spoken form(s)
    
    ━━━━━━━━━━━━━━━━━━
    6) IMAGE SEARCH QUERY
    ━━━━━━━━━━━━━━━━━━
    For EACH card, provide a short keyword or phrase
    (2–6 words, in the target language)
    that could retrieve a representative image
    for the meaning of the sentence.
    
    ━━━━━━━━━━━━━━━━━━
    7) OUTPUT FORMAT (JSON ONLY)
    ━━━━━━━━━━━━━━━━━━
    Return ONLY valid JSON. No markdown. No comments.
    
    The output MUST include a list of cards, and EACH card MUST contain:
    - study_type
    - anki_card_type
    - pattern_trained
    - card fields (front/back/audio_text/image_search_query, etc.)
    
    Schema:
    
    {output_model}
    
    ━━━━━━━━━━━━━━━━━━
    IMPORTANT
    ━━━━━━━━━━━━━━━━━━
    - The declared study focus has absolute priority.
    - The image(s) provide content.
    - Generate only the best cards, with natural high-quality sentences.
    - Output MUST contain between 20 and 30 cards total.
    - Never exceed 30 cards.
    - Vocabulary is a priority.
    
    Now generate the best 20 to 30 Anki cards.
    Output JSON only.
    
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
        prompt = gen_prompt(
            study_focus=payload.get("study_focus") or deck_name,
            target_language=payload.get("target_language") or language,
            output_model=OUTPUT_MODEL,
        )
        model_text, _ = extract_from_images_folder_converse(images_dir=images_dir, prompt=prompt)
        cards_payload = text_to_json(model_text)

        cards = cards_payload.get("cards", [])
        if not isinstance(cards, list):
            raise ValueError("Campo cards invalido no retorno do modelo")
        cards_payload["cards"] = cards[:25]

        next_payload = dict(payload)
        next_payload["study_focus"] = cards_payload.get("study_focus") or payload.get("study_focus") or deck_name
        next_payload["target_language"] = cards_payload.get("target_language") or payload.get("target_language") or language
        next_payload["cards"] = cards_payload["cards"]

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
                "cards_count": len(next_payload["cards"]),
            },
        )
    except Exception as exc:
        if job_id:
            _update_job(job_id, status="FAILED", error_message=str(exc))
        return _response(500, {"error": "Failed in notes_cards_generation", "details": str(exc)})
