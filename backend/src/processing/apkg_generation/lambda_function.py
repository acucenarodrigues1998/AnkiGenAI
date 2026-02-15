import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import boto3
import genanki

s3 = boto3.client("s3")
dynamodb = boto3.resource("dynamodb")

OUTPUT_BUCKET_NAME = os.environ.get("OUTPUT_BUCKET_NAME", "ankigenai-artifacts-bucket")
S3_OBJECT_TAGGING = "project=AnkiGenAI"
JOBS_TABLE_NAME = os.environ.get("JOBS_TABLE_NAME", "anki_jobs")
JOBS_PK_NAME = os.environ.get("JOBS_PK_NAME", "job_id")


def _stable_int_id(s: str) -> int:
    h = hashlib.sha1(s.encode("utf-8")).hexdigest()
    return int(h[:12], 16)


def _safe_tag(s: str) -> str:
    if not s:
        return ""
    s = s.strip().lower()
    s = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in s)
    while "__" in s:
        s = s.replace("__", "_")
    return s.strip("_")


def _unique_media_name(src_path: str) -> str:
    p = Path(src_path)
    ext = p.suffix.lower()
    h = hashlib.sha1(src_path.encode("utf-8")).hexdigest()[:12]
    stem = "".join(ch for ch in p.stem[:40] if ch.isalnum() or ch in ("_", "-"))
    return f"{stem or 'media'}_{h}{ext}"


def _parse_s3_uri(uri: str) -> Optional[tuple[str, str]]:
    if not uri.startswith("s3://"):
        return None
    without_scheme = uri[5:]
    if "/" not in without_scheme:
        return None
    bucket, key = without_scheme.split("/", 1)
    if not bucket or not key:
        return None
    return bucket, key


def _materialize_media(src_path: str, cache_dir: Path) -> Optional[Path]:
    if not src_path:
        return None

    s3_ref = _parse_s3_uri(src_path.strip())
    if s3_ref:
        bucket, key = s3_ref
        cache_dir.mkdir(parents=True, exist_ok=True)
        ext = Path(key).suffix.lower()
        file_name = f"s3_{hashlib.sha1(src_path.encode('utf-8')).hexdigest()[:16]}{ext}"
        local_path = cache_dir / file_name
        if not local_path.exists():
            s3.download_file(bucket, key, str(local_path))
        if local_path.stat().st_size == 0:
            return None
        return local_path

    src = Path(src_path)
    if not src.exists() or src.stat().st_size == 0:
        return None
    return src


def _alias_media(src_path: str, tmp_dir: Path, cache_dir: Path) -> Optional[Path]:
    source = _materialize_media(src_path, cache_dir)
    if not source:
        return None
    tmp_dir.mkdir(parents=True, exist_ok=True)
    name = _unique_media_name(str(source))
    alias = tmp_dir / name
    if not alias.exists():
        alias.write_bytes(source.read_bytes())
    return alias


def _pick_image_path(card: Dict[str, Any]) -> str:
    primary = (card.get("image_primary_path") or "").strip()
    alt = (card.get("image_alternative_path") or "").strip()
    return primary or alt or ""


def make_note_guid(
    *,
    study_focus: str,
    study_type: str,
    anki_card_type: str,
    pattern_trained: str,
    front: str = "",
    back: str = "",
) -> str:
    key = "\n".join(
        [
            study_focus or "",
            study_type or "",
            anki_card_type or "",
            pattern_trained or "",
            front or "",
            back or "",
        ]
    )
    return hashlib.sha1(key.encode("utf-8")).hexdigest()


def build_models(prefix: str = "FF") -> Dict[str, genanki.Model]:
    grammar_model_id = _stable_int_id(f"{prefix}:Grammar")
    vocab_model_id = _stable_int_id(f"{prefix}:Vocab")
    phonetics_model_id = _stable_int_id(f"{prefix}:Phonetics")

    grammar_model = genanki.Model(
        grammar_model_id,
        f"{prefix} Grammar",
        fields=[{"name": "Front"}, {"name": "Back"}, {"name": "Image"}, {"name": "Audio"}, {"name": "Hint"}],
        templates=[
            {
                "name": "Grammar",
                "qfmt": """
<div class=\"front\">
  <div class=\"prompt\">{{Front}}</div>
  <div class=\"img\">{{Image}}</div>
</div>
""".strip(),
                "afmt": """
{{FrontSide}}
<hr id=\"answer\">
<div class=\"back\">{{Back}}</div>
<div class=\"audio\">{{Audio}}</div>
<div class=\"hint\">{{Hint}}</div>
""".strip(),
            }
        ],
        css="""
.card { font-family: Arial; font-size: 22px; text-align: center; color: #111; }
.prompt { margin-bottom: 10px; line-height: 1.35; }
.back { margin-top: 8px; line-height: 1.35; }
img { max-width: 100%; height: auto; border-radius: 12px; }
.hint { margin-top: 10px; font-size: 12px; color: #666; }
""".strip(),
    )

    vocab_model = genanki.Model(
        vocab_model_id,
        f"{prefix} Vocabulary",
        fields=[{"name": "Image"}, {"name": "Word"}, {"name": "Example"}, {"name": "Audio"}, {"name": "Hint"}],
        templates=[
            {
                "name": "Vocab",
                "qfmt": """
<div class=\"front\">
  <div class=\"img\">{{Image}}</div>
</div>
""".strip(),
                "afmt": """
{{FrontSide}}
<hr id=\"answer\">
<div class=\"back\">
  <div class=\"word\">{{Word}}</div>
  <div class=\"example\">{{Example}}</div>
</div>
<div class=\"audio\">{{Audio}}</div>
<div class=\"hint\">{{Hint}}</div>
""".strip(),
            }
        ],
        css="""
.card { font-family: Arial; font-size: 26px; text-align: center; color: #111; }
.word { font-weight: 700; margin-top: 6px; }
.example { font-size: 18px; margin-top: 8px; color: #333; }
img { max-width: 100%; height: auto; border-radius: 12px; }
.hint { margin-top: 10px; font-size: 12px; color: #666; }
""".strip(),
    )

    phonetics_model = genanki.Model(
        phonetics_model_id,
        f"{prefix} Phonetics",
        fields=[
            {"name": "AudioFront"},
            {"name": "Prompt"},
            {"name": "Back"},
            {"name": "AudioA"},
            {"name": "AudioB"},
            {"name": "Hint"},
        ],
        templates=[
            {
                "name": "Phonetics",
                "qfmt": """
<div class=\"front\">
  <div class=\"audio\">{{AudioFront}}</div>
  <div class=\"prompt\">{{Prompt}}</div>
</div>
""".strip(),
                "afmt": """
{{FrontSide}}
<hr id=\"answer\">
<div class=\"back\">{{Back}}</div>
<div class=\"audio\">{{AudioA}} {{AudioB}}</div>
<div class=\"hint\">{{Hint}}</div>
""".strip(),
            }
        ],
        css="""
.card { font-family: Arial; font-size: 22px; text-align: center; color: #111; }
.prompt { margin-top: 10px; }
.back { margin-top: 8px; line-height: 1.35; }
.hint { margin-top: 10px; font-size: 12px; color: #666; }
""".strip(),
    )

    return {"grammar": grammar_model, "vocabulary": vocab_model, "phonetics": phonetics_model}


def create_apkg_multi_models(
    payload: Dict[str, Any],
    out_apkg_path: str,
    *,
    deck_name: Optional[str] = None,
    prefix: str = "FF",
) -> str:
    out_apkg_path = str(out_apkg_path)
    deck_name = deck_name or f"{payload.get('study_focus', 'Deck')} ({payload.get('target_language', '')})".strip()

    deck = genanki.Deck(_stable_int_id(deck_name), deck_name)
    models = build_models(prefix=prefix)

    tmp_dir = Path(out_apkg_path).with_suffix("").parent / (Path(out_apkg_path).stem + "_media_tmp")
    cache_dir = Path(out_apkg_path).with_suffix("").parent / (Path(out_apkg_path).stem + "_source_tmp")
    media_files: List[str] = []

    payload_study_type = (payload.get("study_type") or "").strip().lower()
    target_language = payload.get("target_language", "")
    study_focus = payload.get("study_focus", "")

    for item in payload.get("cards", []):
        st = (item.get("study_type") or payload_study_type or "").strip().lower()
        if st not in ("grammar", "vocabulary", "phonetics"):
            act = (item.get("anki_card_type") or "").lower()
            if act.startswith("vocab"):
                st = "vocabulary"
            elif act.startswith("phonetics"):
                st = "phonetics"
            else:
                st = "grammar"

        model = models[st]
        card_type = item.get("anki_card_type", "")
        pattern = item.get("pattern_trained", "")
        c = item.get("card", {})

        tags = [
            _safe_tag(st),
            _safe_tag(target_language),
            _safe_tag(card_type),
            _safe_tag(pattern),
            _safe_tag(study_focus),
        ]
        tags = [t for t in tags if t]
        hint = f"{card_type} | {pattern}".strip(" |")

        if st == "grammar":
            front = (c.get("front") or "").strip()
            back = (c.get("back") or "").strip()
            img_path = _pick_image_path(c)
            aud_path = (c.get("audio_path") or "").strip()

            img_alias = _alias_media(img_path, tmp_dir, cache_dir) if img_path else None
            aud_alias = _alias_media(aud_path, tmp_dir, cache_dir) if aud_path else None

            image_field = f'<img src="{img_alias.name}">' if img_alias else ""
            audio_field = f"[sound:{aud_alias.name}]" if aud_alias else ""

            if img_alias:
                media_files.append(str(img_alias))
            if aud_alias:
                media_files.append(str(aud_alias))

            guid = make_note_guid(
                study_focus=study_focus,
                study_type=st,
                anki_card_type=card_type,
                pattern_trained=pattern,
                front=front,
                back=back,
            )

            note = genanki.Note(model=model, fields=[front, back, image_field, audio_field, hint], tags=tags, guid=guid)
            deck.add_note(note)
            continue

        if st == "vocabulary":
            back = (c.get("back") or "").strip()
            lines = [ln.strip() for ln in back.splitlines() if ln.strip()]
            word = (c.get("word") or (lines[0] if lines else "")).strip()
            example = (c.get("example") or (lines[1] if len(lines) > 1 else "")).strip()

            img_path = _pick_image_path(c)
            aud_path = (c.get("audio_path") or "").strip()

            img_alias = _alias_media(img_path, tmp_dir, cache_dir) if img_path else None
            aud_alias = _alias_media(aud_path, tmp_dir, cache_dir) if aud_path else None

            image_field = f'<img src="{img_alias.name}">' if img_alias else ""
            audio_field = f"[sound:{aud_alias.name}]" if aud_alias else ""

            if img_alias:
                media_files.append(str(img_alias))
            if aud_alias:
                media_files.append(str(aud_alias))

            guid = make_note_guid(
                study_focus=study_focus,
                study_type=st,
                anki_card_type=card_type,
                pattern_trained=pattern,
                front=word,
                back=example or "",
            )

            note = genanki.Note(model=model, fields=[image_field, word, example, audio_field, hint], tags=tags, guid=guid)
            deck.add_note(note)
            continue

        front_audio_path = (c.get("audio_front_path") or c.get("front_audio_path") or c.get("audio_path") or "").strip()
        audio_a_path = (c.get("audio_a_path") or "").strip()
        audio_b_path = (c.get("audio_b_path") or "").strip()
        prompt = (c.get("prompt") or "Listen.").strip()
        back = (c.get("back") or "").strip()

        af_alias = _alias_media(front_audio_path, tmp_dir, cache_dir) if front_audio_path else None
        a_alias = _alias_media(audio_a_path, tmp_dir, cache_dir) if audio_a_path else None
        b_alias = _alias_media(audio_b_path, tmp_dir, cache_dir) if audio_b_path else None

        audio_front_field = f"[sound:{af_alias.name}]" if af_alias else ""
        audio_a_field = f"[sound:{a_alias.name}]" if a_alias else ""
        audio_b_field = f"[sound:{b_alias.name}]" if b_alias else ""

        if af_alias:
            media_files.append(str(af_alias))
        if a_alias:
            media_files.append(str(a_alias))
        if b_alias:
            media_files.append(str(b_alias))

        guid = make_note_guid(
            study_focus=study_focus,
            study_type=st,
            anki_card_type=card_type,
            pattern_trained=pattern,
            front=prompt,
            back=back,
        )

        note = genanki.Note(
            model=model,
            fields=[audio_front_field, prompt, back, audio_a_field, audio_b_field, hint],
            tags=tags,
            guid=guid,
        )
        deck.add_note(note)

    seen = set()
    uniq_media = []
    for p in media_files:
        if p not in seen:
            seen.add(p)
            uniq_media.append(p)

    pkg = genanki.Package(deck)
    pkg.media_files = uniq_media
    pkg.write_to_file(out_apkg_path)
    return out_apkg_path


def _response(status_code: int, payload: dict) -> dict:
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(payload),
    }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _jobs_table():
    return dynamodb.Table(JOBS_TABLE_NAME)


def _update_job(job_id: str, *, status: str, extra_values: Optional[Dict[str, Any]] = None) -> None:
    if not job_id:
        return

    update_parts = ["#status = :status", "updated_at = :updated_at"]
    expr_values: Dict[str, Any] = {
        ":status": status,
        ":updated_at": _now_iso(),
    }
    expr_names = {
        "#status": "status",
        "#job_pk": JOBS_PK_NAME,
    }

    for key, value in (extra_values or {}).items():
        if value is None:
            continue
        token = f":{key}"
        update_parts.append(f"{key} = {token}")
        expr_values[token] = value

    _jobs_table().update_item(
        Key={JOBS_PK_NAME: job_id},
        UpdateExpression="SET " + ", ".join(update_parts),
        ConditionExpression="attribute_exists(#job_pk)",
        ExpressionAttributeNames=expr_names,
        ExpressionAttributeValues=expr_values,
    )


def _safe_update_job(job_id: str, *, status: str, extra_values: Optional[Dict[str, Any]] = None) -> None:
    try:
        _update_job(job_id, status=status, extra_values=extra_values)
    except Exception as exc:
        print(f"Failed to update job {job_id} with status {status}: {exc}")


def lambda_handler(event, context):
    job_id: Optional[str] = None
    try:
        payload = json.loads(event["body"]) if isinstance(event, dict) and isinstance(event.get("body"), str) else event
        if not isinstance(payload, dict):
            return _response(400, {"error": "Invalid payload"})

        job_id = payload.get("job_id")
        if not job_id:
            return _response(400, {"error": "Missing required field: job_id"})

        _update_job(job_id, status="PROCESSING")

        apkg_name = payload.get("apkg_file_name") or f"{job_id}.apkg"
        out_path = str(Path("/tmp") / apkg_name)

        written_path = create_apkg_multi_models(
            payload=payload,
            out_apkg_path=out_path,
            deck_name=payload.get("deck_name"),
            prefix=payload.get("model_prefix", "FF"),
        )

        result = {
            "job_id": job_id,
            "apkg_local_path": written_path,
            "apkg_file_name": Path(written_path).name,
        }

        if OUTPUT_BUCKET_NAME:
            output_key = payload.get("output_key") or f"output/{job_id}/{Path(written_path).name}"
            s3.upload_file(
                written_path,
                OUTPUT_BUCKET_NAME,
                output_key,
                ExtraArgs={"Tagging": S3_OBJECT_TAGGING},
            )
            result["output_bucket"] = OUTPUT_BUCKET_NAME
            result["output_key"] = output_key
            result["output_s3_uri"] = f"s3://{OUTPUT_BUCKET_NAME}/{output_key}"

            _update_job(
                job_id,
                status="COMPLETED",
                extra_values={
                    "output_bucket": OUTPUT_BUCKET_NAME,
                    "output_key": output_key,
                    "output_s3_uri": result["output_s3_uri"],
                    "apkg_file_name": Path(written_path).name,
                    "error_message": None,
                },
            )
        else:
            _update_job(
                job_id,
                status="COMPLETED",
                extra_values={
                    "apkg_file_name": Path(written_path).name,
                    "error_message": None,
                },
            )

        return _response(200, result)
    except Exception as exc:
        _safe_update_job(
            job_id or "",
            status="FAILED",
            extra_values={"error_message": str(exc)},
        )
        return _response(500, {"error": "Failed to generate apkg", "details": str(exc)})
    finally:
        media_tmp_candidates = list(Path("/tmp").glob("*_media_tmp"))
        for candidate in media_tmp_candidates:
            if candidate.is_dir():
                shutil.rmtree(candidate, ignore_errors=True)
        source_tmp_candidates = list(Path("/tmp").glob("*_source_tmp"))
        for candidate in source_tmp_candidates:
            if candidate.is_dir():
                shutil.rmtree(candidate, ignore_errors=True)
