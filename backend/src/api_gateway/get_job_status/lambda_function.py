import json
import os
from typing import Any, Dict, Optional

import boto3

dynamodb = boto3.resource("dynamodb")

JOBS_TABLE_NAME = os.environ.get("JOBS_TABLE_NAME", "anki_jobs")
JOBS_PK_NAME = os.environ.get("JOBS_PK_NAME", "job_id")
FINISHED_STATUSES = {"COMPLETED", "FAILED", "CANCELLED"}


def _response(status_code: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload),
    }


def _extract_job_id(event: Dict[str, Any]) -> Optional[str]:
    path_params = event.get("pathParameters") or {}
    query_params = event.get("queryStringParameters") or {}
    return path_params.get("job_id") or query_params.get("job_id")


def lambda_handler(event, context):
    try:
        job_id = _extract_job_id(event or {})
        if not job_id:
            return _response(400, {"error": "Missing required parameter: job_id"})

        table = dynamodb.Table(JOBS_TABLE_NAME)
        response = table.get_item(Key={JOBS_PK_NAME: job_id})
        item = response.get("Item")
        if not item:
            return _response(404, {"error": "Job not found", "job_id": job_id})

        status = item.get("status", "UNKNOWN")
        is_finished = status in FINISHED_STATUSES

        return _response(
            200,
            {
                "job_id": job_id,
                "status": status,
                "is_finished": is_finished,
                "current_stage": item.get("current_stage"),
                "updated_at": item.get("updated_at"),
                "created_at": item.get("created_at"),
                "error_message": item.get("error_message"),
            },
        )
    except Exception as exc:
        return _response(500, {"error": "Failed to fetch job status", "details": str(exc)})
