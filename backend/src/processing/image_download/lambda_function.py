import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

import boto3
import requests

dynamodb = boto3.resource("dynamodb")
lambda_client = boto3.client("lambda")
secretsmanager = boto3.client("secretsmanager")
s3 = boto3.client("s3")

JOBS_TABLE_NAME = os.environ.get("JOBS_TABLE_NAME", "anki_jobs")
JOBS_PK_NAME = os.environ.get("JOBS_PK_NAME", "job_id")
NEXT_FUNCTION_NAME = os.environ.get("NEXT_FUNCTION_NAME", "audio_generation")
SERPER_API_SECRET_NAME = os.environ.get("SERPER_API_SECRET_NAME", "serper_api_key")
ARTIFACTS_BUCKET_NAME = os.environ.get("ARTIFACTS_BUCKET_NAME", "ankigenai-artifacts-bucket")
CURRENT_STAGE = "IMAGE_DOWNLOAD"


class SerperError(RuntimeError):
    pass


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _response(status_code: int, payload: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload),
    }


def _extract_payload(event: dict) -> dict:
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


def _safe_slug(s: str, max_len: int = 60) -> str:
    s = (s or "").lower().strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[^a-z0-9 _-]", "", s)
    return s.replace(" ", "_")[:max_len] or "image"


def _hash_short(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def language_to_google_params(lang: str) -> dict:
    if not lang:
        return {"hl": "en", "gl": "us"}

    parts = lang.split("-")
    if len(parts) == 1:
        base = parts[0].lower()
        return {
            "en": {"hl": "en", "gl": "us"},
            "pt": {"hl": "pt", "gl": "br"},
            "es": {"hl": "es", "gl": "es"},
            "fr": {"hl": "fr", "gl": "fr"},
            "de": {"hl": "de", "gl": "de"},
            "it": {"hl": "it", "gl": "it"},
            "ja": {"hl": "ja", "gl": "jp"},
            "ko": {"hl": "ko", "gl": "kr"},
        }.get(base, {"hl": "en", "gl": "us"})

    return {"hl": parts[0].lower(), "gl": parts[1].lower()}


def _load_serper_api_key(secret_id: str) -> str:
    response = secretsmanager.get_secret_value(SecretId=secret_id)
    raw = response.get("SecretString") or ""
    if not raw:
        raise RuntimeError(f"Secret {secret_id} is empty")

    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return (
                parsed.get("serper_api_key")
                or parsed.get("api_key")
                or parsed.get("SERPER_API_KEY")
                or raw
            )
    except json.JSONDecodeError:
        pass

    return raw


def serper_primary_and_alternative(
    *,
    query: str,
    api_key: str,
    gl: str,
    hl: str,
    safe: str = "active",
    timeout: int = 30,
):
    headers = {
        "X-API-KEY": api_key,
        "Content-Type": "application/json",
    }
    payload = {
        "q": query,
        "gl": gl,
        "hl": hl,
        "safe": safe,
        "num": 2,
    }

    response = requests.post(
        "https://google.serper.dev/images",
        headers=headers,
        json=payload,
        timeout=timeout,
    )
    if not response.ok:
        raise SerperError(f"HTTP {response.status_code}: {response.text[:300]}")

    images = response.json().get("images", [])
    return {
        "primary": images[0] if len(images) > 0 else None,
        "alternative": images[1] if len(images) > 1 else None,
    }


def download_image(url: str, out_path: Path, timeout: int = 30) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    response = requests.get(url, timeout=timeout, stream=True)
    response.raise_for_status()
    with open(out_path, "wb") as f:
        for chunk in response.iter_content(1024 * 128):
            if chunk:
                f.write(chunk)
    return out_path


def _upload_image_to_s3(local_path: Path, *, job_id: str, card_folder: str, file_name: str) -> str:
    key = f"artifacts/{job_id}/downloaded_images/{card_folder}/{file_name}"
    s3.upload_file(
        str(local_path),
        ARTIFACTS_BUCKET_NAME,
        key,
        ExtraArgs={"Tagging": "project=AnkiGenAI"},
    )
    return f"s3://{ARTIFACTS_BUCKET_NAME}/{key}"


def attach_serper_images_to_payload(
    payload: dict,
    *,
    serper_api_key: str,
    images_dir: str,
    safe: str = "active",
) -> dict:
    base_dir = Path(images_dir)
    base_dir.mkdir(parents=True, exist_ok=True)

    target_language = payload.get("target_language") or payload.get("language") or ""
    payload_study_type = (payload.get("study_type") or "").strip().lower()
    params = language_to_google_params(target_language)
    hl = params["hl"]
    gl = params["gl"]

    for idx, item in enumerate(payload.get("cards", []), start=1):
        item_study_type = (item.get("study_type") or payload_study_type or "").strip().lower()
        anki_card_type = (item.get("anki_card_type") or "").strip().lower()
        card = item.get("card", item)

        if item_study_type == "phonetics" or anki_card_type.startswith("phonetics_"):
            card["image_primary_path"] = ""
            card["image_alternative_path"] = ""
            card["image_primary_url"] = ""
            card["image_alternative_url"] = ""
            continue

        query_target = (card.get("image_search_query") or "").strip()
        if not query_target:
            card["image_primary_path"] = ""
            card["image_alternative_path"] = ""
            card["image_primary_url"] = ""
            card["image_alternative_url"] = ""
            continue

        query_fallback = (
            card.get("image_search_query_fallback")
            or card.get("image_search_query_en")
            or query_target
        )

        results = serper_primary_and_alternative(
            query=query_target,
            api_key=serper_api_key,
            hl=hl,
            gl=gl,
            safe=safe,
        )
        primary = results["primary"]
        alternative = results["alternative"]

        if primary is None or alternative is None:
            fallback_results = serper_primary_and_alternative(
                query=query_fallback,
                api_key=serper_api_key,
                hl="en",
                gl="us",
                safe=safe,
            )
            primary = primary or fallback_results["primary"]
            alternative = alternative or fallback_results["alternative"]

        slug = _safe_slug(query_target)
        card_dir = base_dir / f"{idx:03d}_{slug}"

        card["image_primary_path"] = ""
        card["image_alternative_path"] = ""

        if primary and primary.get("imageUrl"):
            url = primary["imageUrl"]
            fname = f"primary_{_hash_short(url)}.jpg"
            try:
                path = download_image(url, card_dir / fname)
                card["image_primary_path"] = _upload_image_to_s3(
                    path, job_id=payload.get("job_id", "job"), card_folder=f"{idx:03d}_{slug}", file_name=fname
                )
            except Exception:
                pass

        if alternative and alternative.get("imageUrl"):
            url = alternative["imageUrl"]
            fname = f"alt_{_hash_short(url)}.jpg"
            try:
                path = download_image(url, card_dir / fname)
                card["image_alternative_path"] = _upload_image_to_s3(
                    path, job_id=payload.get("job_id", "job"), card_folder=f"{idx:03d}_{slug}", file_name=fname
                )
            except Exception:
                pass

        card["image_primary_url"] = primary.get("imageUrl") if primary else ""
        card["image_alternative_url"] = alternative.get("imageUrl") if alternative else ""

    payload["image_search_meta"] = {
        "provider": "serper_google_images",
        "images_dir": images_dir,
        "safe": safe,
        "skipped_phonetics_images": True,
    }
    return payload


def lambda_handler(event, context):
    job_id: Optional[str] = None
    try:
        payload = _extract_payload(event)
        if not isinstance(payload, dict):
            return _response(400, {"error": "Invalid payload"})

        job_id = payload.get("job_id")
        if not job_id:
            return _response(400, {"error": "Missing required field: job_id"})

        _update_job(job_id, status="PROCESSING")

        serper_api_key = _load_serper_api_key(SERPER_API_SECRET_NAME)
        images_dir = f"/tmp/anki_images/{job_id}"
        payload = attach_serper_images_to_payload(
            payload,
            serper_api_key=serper_api_key,
            images_dir=images_dir,
            safe="active",
        )

        lambda_client.invoke(
            FunctionName=NEXT_FUNCTION_NAME,
            InvocationType="Event",
            Payload=json.dumps(payload).encode("utf-8"),
        )

        return _response(202, {"job_id": job_id, "status": "PROCESSING", "current_stage": CURRENT_STAGE})
    except Exception as exc:
        if job_id:
            _update_job(job_id, status="FAILED", error_message=str(exc))
        return _response(500, {"error": "Failed in image_download", "details": str(exc)})
