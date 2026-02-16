import json
import os
import re
import uuid
import base64
from datetime import datetime, timezone

import boto3
from aws_lambda_powertools.utilities.typing import LambdaContext

dynamodb = boto3.resource("dynamodb")
lambda_client = boto3.client("lambda")
sqs_client = boto3.client("sqs")

DECKS_TABLE_NAME = os.environ.get("DECKS_TABLE_NAME", "anki_decks")
JOBS_TABLE_NAME = os.environ.get("JOBS_TABLE_NAME", "anki_jobs")
NEXT_FUNCTION_NAME = os.environ.get("NEXT_FUNCTION_NAME", "notes_cards_generation")
DECKS_PK_NAME = os.environ.get("DECKS_PK_NAME", "deckID")
JOBS_PK_NAME = os.environ.get("JOBS_PK_NAME", "job_id")
JOBS_QUEUE_URL = os.environ.get("JOBS_QUEUE_URL", "")
PROJECT_TAG_VALUE = "AnkiGenAI"


def _response(status_code: int, payload: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload),
    }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slugify(value: str) -> str:
    normalized = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower())
    return normalized.strip("-")


def _extract_payload(event: dict) -> dict:
    body = event.get("body")
    if body:
        if event.get("isBase64Encoded"):
            decoded = base64.b64decode(body).decode("utf-8")
            return json.loads(decoded)
        if isinstance(body, str):
            return json.loads(body)
        return body
    return event


def _invoke_next(payload: dict) -> None:
    lambda_client.invoke(
        FunctionName=NEXT_FUNCTION_NAME,
        InvocationType="Event",
        Payload=json.dumps(payload).encode("utf-8"),
    )


def _enqueue_job(payload: dict) -> None:
    sqs_client.send_message(
        QueueUrl=JOBS_QUEUE_URL,
        MessageBody=json.dumps(payload),
    )


def lambda_handler(event: dict, context: LambdaContext):
    print("=== Event Controller Start ===")
    if not NEXT_FUNCTION_NAME:
        return _response(500, {"error": "NEXT_FUNCTION_NAME is not configured"})

    try:
        payload = _extract_payload(event)
        language = payload.get("language")
        deck_name = payload.get("deck_name")
        image_folder_key = payload.get("image_folder_key")
        language_data_key = payload.get("language_data_key")

        if not language or not deck_name or not image_folder_key:
            return _response(
                400,
                {
                    "error": "Missing required fields: language, deck_name, image_folder_key",
                },
            )

        now = _now_iso()
        deck_id = _slugify(f"{language}-{deck_name}")
        job_id = str(uuid.uuid4())

        decks_table = dynamodb.Table(DECKS_TABLE_NAME)
        jobs_table = dynamodb.Table(JOBS_TABLE_NAME)

        existing_deck = decks_table.get_item(Key={DECKS_PK_NAME: deck_id}).get("Item")
        if not existing_deck:
            decks_table.put_item(
                Item={
                    DECKS_PK_NAME: deck_id,
                    "project": PROJECT_TAG_VALUE,
                    "deck_name": deck_name,
                    "language": language,
                    "created_at": now,
                    "updated_at": now,
                    "last_image_folder_key": image_folder_key,
                }
            )

        jobs_table.put_item(
            Item={
                JOBS_PK_NAME: job_id,
                "project": PROJECT_TAG_VALUE,
                "deck_id": deck_id,
                "deck_name": deck_name,
                "language": language,
                "image_folder_key": image_folder_key,
                "language_data_key": language_data_key,
                "status": "QUEUED",
                "created_at": now,
                "updated_at": now,
            }
        )

        next_payload = {
            "job_id": job_id,
            "project": PROJECT_TAG_VALUE,
            "deck_id": deck_id,
            "deck_name": deck_name,
            "language": language,
            "image_folder_key": image_folder_key,
            "language_data_key": language_data_key,
        }
        if JOBS_QUEUE_URL:
            _enqueue_job(next_payload)
        else:
            _invoke_next(next_payload)

        print("=== Event Controller End ===")
        return _response(
            202,
            {
                "job_id": job_id,
                "deck_id": deck_id,
                "status": "QUEUED",
                "next": "sqs" if JOBS_QUEUE_URL else NEXT_FUNCTION_NAME,
            },
        )
    except json.JSONDecodeError:
        return _response(400, {"error": "Invalid JSON payload"})
    except Exception as exc:
        print(f"Event controller error: {exc}")
        return _response(500, {"error": "Internal server error"})
