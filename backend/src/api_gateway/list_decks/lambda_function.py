import json
import os
from typing import Any, Dict, List, Optional

import boto3

dynamodb = boto3.resource("dynamodb")

DECKS_TABLE_NAME = os.environ.get("DECKS_TABLE_NAME", "anki_decks")
DECKS_PK_NAME = os.environ.get("DECKS_PK_NAME", "deckID")


def _response(status_code: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload),
    }


def _extract_language_filter(event: Dict[str, Any]) -> Optional[str]:
    query_params = event.get("queryStringParameters") or {}
    language = (query_params.get("language") or "").strip()
    return language or None


def _scan_decks(*, language: Optional[str] = None) -> List[Dict[str, Any]]:
    table = dynamodb.Table(DECKS_TABLE_NAME)
    kwargs: Dict[str, Any] = {
        "ProjectionExpression": f"{DECKS_PK_NAME}, deck_name, #lang, created_at, updated_at, last_image_folder_key",
        "ExpressionAttributeNames": {"#lang": "language"},
    }

    if language:
        kwargs["FilterExpression"] = "#lang = :lang"
        kwargs["ExpressionAttributeValues"] = {":lang": language}

    items: List[Dict[str, Any]] = []
    while True:
        response = table.scan(**kwargs)
        items.extend(response.get("Items", []))
        last_key = response.get("LastEvaluatedKey")
        if not last_key:
            break
        kwargs["ExclusiveStartKey"] = last_key

    items.sort(key=lambda d: d.get("updated_at") or d.get("created_at") or "", reverse=True)
    return items


def lambda_handler(event, context):
    try:
        language = _extract_language_filter(event or {})
        decks = _scan_decks(language=language)
        return _response(
            200,
            {
                "count": len(decks),
                "language_filter": language,
                "decks": decks,
            },
        )
    except Exception as exc:
        return _response(500, {"error": "Failed to list decks", "details": str(exc)})
