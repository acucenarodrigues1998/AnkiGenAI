import base64
import json
import os
import re
import uuid
from datetime import datetime, timezone

import boto3

s3 = boto3.client("s3")

INPUT_BUCKET_NAME = os.environ.get("INPUT_BUCKET_NAME", "ankigenai-artifacts-bucket")
PROJECT_TAG_KEY = "project"
PROJECT_TAG_VALUE = "AnkiGenAI"
S3_OBJECT_TAGGING = f"{PROJECT_TAG_KEY}={PROJECT_TAG_VALUE}"


def _response(status_code: int, payload: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload),
    }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_file_name(file_name: str) -> str:
    sanitized = re.sub(r"[^a-zA-Z0-9._-]", "_", file_name)
    return sanitized or f"image-{uuid.uuid4()}.bin"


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


def lambda_handler(event, context):
    if not INPUT_BUCKET_NAME:
        return _response(500, {"error": "INPUT_BUCKET_NAME is not configured"})

    try:
        payload = _extract_payload(event)
        language = payload.get("language")
        deck_name = payload.get("deck_name")
        images = payload.get("images", [])

        if not language or not deck_name:
            return _response(400, {"error": "Missing required fields: language, deck_name"})
        if not isinstance(images, list) or not images:
            return _response(400, {"error": "images must be a non-empty list"})

        request_id = str(uuid.uuid4())
        base_prefix = f"input/{request_id}"
        image_prefix = f"{base_prefix}/images"
        language_data_prefix = f"{base_prefix}/language_data/{language}"

        uploaded_images = []
        for image in images:
            file_name = image.get("file_name")
            content_base64 = image.get("content_base64")
            content_type = image.get("content_type", "application/octet-stream")

            if not file_name or not content_base64:
                return _response(
                    400,
                    {
                        "error": "Each image must include file_name and content_base64",
                    },
                )

            image_bytes = base64.b64decode(content_base64)
            safe_name = _safe_file_name(file_name)
            image_key = f"{image_prefix}/{safe_name}"

            s3.put_object(
                Bucket=INPUT_BUCKET_NAME,
                Key=image_key,
                Body=image_bytes,
                ContentType=content_type,
                Tagging=S3_OBJECT_TAGGING,
            )
            uploaded_images.append(image_key)

        metadata = {
            "request_id": request_id,
            "language": language,
            "deck_name": deck_name,
            "image_keys": uploaded_images,
            "created_at": _now_iso(),
        }
        language_data_key = f"{language_data_prefix}/metadata.json"
        s3.put_object(
            Bucket=INPUT_BUCKET_NAME,
            Key=language_data_key,
            Body=json.dumps(metadata).encode("utf-8"),
            ContentType="application/json",
            Tagging=S3_OBJECT_TAGGING,
        )

        return _response(
            201,
            {
                "message": "Images uploaded successfully",
                "bucket": INPUT_BUCKET_NAME,
                "image_folder_key": f"{image_prefix}/",
                "language_data_key": language_data_key,
                "uploaded_images_count": len(uploaded_images),
            },
        )
    except json.JSONDecodeError:
        return _response(400, {"error": "Invalid JSON payload"})
    except Exception as exc:
        print(f"Upload input images error: {exc}")
        return _response(500, {"error": "Internal server error"})
