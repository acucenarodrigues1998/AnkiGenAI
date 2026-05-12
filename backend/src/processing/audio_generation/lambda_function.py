import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Literal, Optional

import boto3
from botocore.exceptions import ClientError

dynamodb = boto3.resource("dynamodb")
lambda_client = boto3.client("lambda")
s3 = boto3.client("s3")

JOBS_TABLE_NAME = os.environ.get("JOBS_TABLE_NAME", "anki_jobs")
JOBS_PK_NAME = os.environ.get("JOBS_PK_NAME", "job_id")
NEXT_FUNCTION_NAME = os.environ.get("NEXT_FUNCTION_NAME", "apkg_generation")
ARTIFACTS_BUCKET_NAME = os.environ.get("ARTIFACTS_BUCKET_NAME", "ankigenai-artifacts-bucket")
POLLY_REGION = os.environ.get("POLLY_REGION", "us-east-1")
CURRENT_STAGE = "AUDIO_GENERATION"
TextType = Literal["text", "ssml"]


DEFAULT_VOICES = {
    "en": {"voice": "Joanna", "engine": "neural"},
    "en-US": {"voice": "Joanna", "engine": "neural"},
    "en-GB": {"voice": "Amy", "engine": "neural"},
    "es": {"voice": "Lupe", "engine": "neural"},
    "es-ES": {"voice": "Lucia", "engine": "neural"},
    "es-MX": {"voice": "Mia", "engine": "neural"},
    "fr": {"voice": "Lea", "engine": "neural"},
    "fr-FR": {"voice": "Lea", "engine": "neural"},
    "de": {"voice": "Vicki", "engine": "neural"},
    "it": {"voice": "Bianca", "engine": "neural"},
    "pt-BR": {"voice": "Camila", "engine": "neural"},
    "pt-PT": {"voice": "Ines", "engine": "standard"},
    "ja": {"voice": "Takumi", "engine": "neural"},
    "ko": {"voice": "Seoyeon", "engine": "neural"},
}


LANGUAGE_NAME_TO_CODE = {
    "english": "en-US",
    "french": "fr-FR",
    "francais": "fr-FR",
    "spanish": "es-ES",
    "espanol": "es-ES",
    "portuguese": "pt-BR",
    "portugues": "pt-BR",
    "german": "de-DE",
    "italian": "it-IT",
    "japanese": "ja-JP",
    "korean": "ko-KR",
}

BARE_CODE_TO_LOCALE = {
    "en": "en-US",
    "es": "es-ES",
    "fr": "fr-FR",
    "de": "de-DE",
    "it": "it-IT",
    "pt": "pt-BR",
    "ja": "ja-JP",
    "ko": "ko-KR",
}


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


def make_polly_client(region: str = "us-east-1"):
    return boto3.client("polly", region_name=region)


def _safe_filename(s: str, max_len: int = 120) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"[^a-zA-Z0-9._ -]", "", s)
    return (s[:max_len] or "audio").strip().replace(" ", "_")


def _hash_key(*parts: str) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()[:24]


def _upload_audio_to_s3(local_path: Path, *, job_id: str, card_index: int, field_name: str) -> str:
    key = f"artifacts/{job_id}/generated_audio/card_{card_index:03d}/{field_name}_{local_path.name}"
    s3.upload_file(
        str(local_path),
        ARTIFACTS_BUCKET_NAME,
        key,
        ExtraArgs={"Tagging": "project=AnkiGenAI"},
    )
    return f"s3://{ARTIFACTS_BUCKET_NAME}/{key}"


def polly_tts_to_mp3(
    polly,
    text: str,
    out_dir: str = "anki_audio",
    voice_id: str = "Joanna",
    engine: Literal["standard", "neural"] = "neural",
    language_code: Optional[str] = None,
    text_type: TextType = "text",
    sample_rate: str = "22050",
    filename_hint: Optional[str] = None,
    cache: bool = True,
) -> str:
    if not text or not text.strip():
        raise ValueError("Empty text")

    out_dir_path = Path(out_dir)
    out_dir_path.mkdir(parents=True, exist_ok=True)

    key = _hash_key(voice_id, engine, language_code or "", text_type, sample_rate, text.strip())
    hint = _safe_filename(filename_hint or text[:60])
    out_path = out_dir_path / f"{hint}__{key}.mp3"

    if cache and out_path.exists() and out_path.stat().st_size > 0:
        return str(out_path)

    kwargs = dict(
        OutputFormat="mp3",
        Text=text,
        VoiceId=voice_id,
        Engine=engine,
        SampleRate=sample_rate,
        TextType="ssml" if text_type == "ssml" else "text",
    )
    if language_code:
        kwargs["LanguageCode"] = language_code

    try:
        resp = polly.synthesize_speech(**kwargs)
    except ClientError as e:
        raise RuntimeError(f"Polly synthesize_speech falhou: {e}") from e

    stream = resp.get("AudioStream")
    if stream is None:
        raise RuntimeError("Polly response did not include AudioStream.")

    with open(out_path, "wb") as f:
        f.write(stream.read())

    if out_path.stat().st_size == 0:
        raise RuntimeError("Generated MP3 file is empty.")

    return str(out_path)


def resolve_voice(target_language: str) -> dict:
    if target_language in DEFAULT_VOICES:
        return DEFAULT_VOICES[target_language]
    prefix = (target_language or "").split("-")[0]
    if prefix in DEFAULT_VOICES:
        return DEFAULT_VOICES[prefix]
    return {"voice": "Joanna", "engine": "standard"}


def normalize_language_code(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""

    normalized = raw.replace("_", "-")

    lower = normalized.lower()
    if lower in LANGUAGE_NAME_TO_CODE:
        return LANGUAGE_NAME_TO_CODE[lower]

    if lower in BARE_CODE_TO_LOCALE:
        return BARE_CODE_TO_LOCALE[lower]

    if normalized in DEFAULT_VOICES:
        return normalized

    # Try common BCP-47 casing normalization (e.g. fr-fr -> fr-FR)
    parts = normalized.split("-")
    if len(parts) == 2:
        candidate = f"{parts[0].lower()}-{parts[1].upper()}"
        if candidate in DEFAULT_VOICES:
            return candidate
        if parts[0].lower() in BARE_CODE_TO_LOCALE:
            return BARE_CODE_TO_LOCALE[parts[0].lower()]
        return candidate

    return normalized


def _generate_audio_field(
    polly_client,
    *,
    card: Dict[str, Any],
    text_key: str,
    path_key: str,
    out_dir: str,
    voice: str,
    engine: str,
    language_code: Optional[str],
    card_index: int,
    filename_suffix: str,
    job_id: str,
) -> None:
    text = (card.get(text_key) or "").strip()
    if not text:
        card[path_key] = ""
        return

    local_path = polly_tts_to_mp3(
        polly=polly_client,
        text=text,
        out_dir=out_dir,
        voice_id=voice,
        engine=engine,  # type: ignore[arg-type]
        language_code=language_code,
        text_type="text",
        filename_hint=f"card_{card_index}_{filename_suffix}",
        cache=True,
    )
    card[path_key] = _upload_audio_to_s3(Path(local_path), job_id=job_id, card_index=card_index, field_name=path_key)


def _iter_payload_cards(payload: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    themes = payload.get("themes")
    if not isinstance(themes, list):
        raise ValueError("payload precisa ter cards em 'themes[].cards'")
    for theme in themes:
        if not isinstance(theme, dict):
            continue
        cards = theme.get("cards", [])
        if not isinstance(cards, list):
            continue
        for card in cards:
            if isinstance(card, dict):
                yield card


def add_audio_paths(
    polly_client,
    payload: Dict[str, Any],
    out_dir: str = "anki_audio",
    audio_key: str = "audio_text",
) -> Dict[str, Any]:
    themes = payload.get("themes")
    if not isinstance(themes, list):
        raise ValueError("payload precisa ter cards em 'themes[].cards'")
    has_cards = any(isinstance(t, dict) and isinstance(t.get("cards"), list) and t.get("cards") for t in themes)
    if not has_cards:
        raise ValueError("payload precisa ter cards em 'themes[].cards'")

    target_language = payload.get("target_language") or payload.get("language") or ""
    language_code = normalize_language_code(payload.get("language_code") or target_language or payload.get("language") or "")
    vc = resolve_voice(language_code or target_language)
    job_id = payload.get("job_id", "job")

    for i, card in enumerate(_iter_payload_cards(payload), start=1):
        _generate_audio_field(
            polly_client,
            card=card,
            text_key=audio_key,
            path_key="audio_path",
            out_dir=out_dir,
            voice=vc["voice"],
            engine=vc["engine"],
            language_code=language_code or None,
            card_index=i,
            filename_suffix="main",
            job_id=job_id,
        )
        _generate_audio_field(
            polly_client,
            card=card,
            text_key="audio_front_text",
            path_key="audio_front_path",
            out_dir=out_dir,
            voice=vc["voice"],
            engine=vc["engine"],
            language_code=language_code or None,
            card_index=i,
            filename_suffix="front",
            job_id=job_id,
        )
        _generate_audio_field(
            polly_client,
            card=card,
            text_key="audio_a_text",
            path_key="audio_a_path",
            out_dir=out_dir,
            voice=vc["voice"],
            engine=vc["engine"],
            language_code=language_code or None,
            card_index=i,
            filename_suffix="a",
            job_id=job_id,
        )
        _generate_audio_field(
            polly_client,
            card=card,
            text_key="audio_b_text",
            path_key="audio_b_path",
            out_dir=out_dir,
            voice=vc["voice"],
            engine=vc["engine"],
            language_code=language_code or None,
            card_index=i,
            filename_suffix="b",
            job_id=job_id,
        )

    payload["tts_meta"] = {
        "provider": "amazon_polly",
        "target_language": language_code or target_language,
        "voice_id": vc["voice"],
        "engine": vc["engine"],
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

        polly_client = make_polly_client(region=POLLY_REGION)
        payload = add_audio_paths(
            polly_client=polly_client,
            payload=payload,
            out_dir=f"/tmp/anki_audio/{job_id}",
            audio_key="audio_text",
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
        return _response(500, {"error": "Failed in audio_generation", "details": str(exc)})
