import json
import os
from typing import Any, Dict, Optional

import boto3

s3 = boto3.client("s3")
dynamodb = boto3.resource("dynamodb")

JOBS_TABLE_NAME = os.environ.get("JOBS_TABLE_NAME", "anki_jobs")
JOBS_PK_NAME = os.environ.get("JOBS_PK_NAME", "job_id")
OUTPUT_BUCKET_NAME = os.environ.get("OUTPUT_BUCKET_NAME", "ankigenai-artifacts-bucket")
DEFAULT_URL_EXPIRATION_SECONDS = int(os.environ.get("DOWNLOAD_URL_EXPIRATION_SECONDS", "3600"))


def _response(status_code: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
        },
        "body": json.dumps(payload),
    }


def _parse_bool(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in ("1", "true", "t", "yes", "y")


def _extract_job_id(event: Dict[str, Any]) -> Optional[str]:
    path_params = event.get("pathParameters") or {}
    query_params = event.get("queryStringParameters") or {}
    return path_params.get("job_id") or query_params.get("job_id")


def _extract_expires_in(event: Dict[str, Any]) -> int:
    query_params = event.get("queryStringParameters") or {}
    raw = query_params.get("expires_in")
    if not raw:
        return DEFAULT_URL_EXPIRATION_SECONDS
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_URL_EXPIRATION_SECONDS
    return max(60, min(value, 86400))


def _jobs_table():
    return dynamodb.Table(JOBS_TABLE_NAME)


def _get_job(job_id: str) -> Optional[Dict[str, Any]]:
    response = _jobs_table().get_item(Key={JOBS_PK_NAME: job_id})
    return response.get("Item")


def lambda_handler(event, context):
    try:
        job_id = _extract_job_id(event or {})
        if not job_id:
            return _response(400, {"error": "Missing required parameter: job_id"})

        job = _get_job(job_id)
        if not job:
            return _response(404, {"error": "Job not found", "job_id": job_id})

        status = job.get("status", "UNKNOWN")
        output_key = job.get("output_key")
        output_bucket = job.get("output_bucket") or OUTPUT_BUCKET_NAME

        result: Dict[str, Any] = {
            "job_id": job_id,
            "status": status,
            "output_bucket": output_bucket,
            "output_key": output_key,
            "output_s3_uri": job.get("output_s3_uri"),
            "apkg_file_name": job.get("apkg_file_name"),
        }

        if status != "COMPLETED" or not output_key:
            return _response(200, result)

        expires_in = _extract_expires_in(event)
        presigned_url = s3.generate_presigned_url(
            ClientMethod="get_object",
            Params={
                "Bucket": output_bucket,
                "Key": output_key,
                "ResponseContentType": "application/octet-stream",
                "ResponseContentDisposition": f'attachment; filename="{job.get("apkg_file_name") or "deck.apkg"}"',
            },
            ExpiresIn=expires_in,
        )
        result["download_url"] = presigned_url
        result["download_url_expires_in"] = expires_in

        query_params = event.get("queryStringParameters") or {}
        if _parse_bool(query_params.get("redirect")):
            return {
                "statusCode": 302,
                "headers": {"Location": presigned_url},
                "body": "",
            }

        return _response(200, result)
    except Exception as exc:
        return _response(500, {"error": "Failed to fetch deck download", "details": str(exc)})
