import base64
import json
import mimetypes
import time
from typing import Any, Dict, List, Optional, Tuple

import requests
import streamlit as st

SUPPORTED_LANGUAGE_CODES = [
    "en-US",
    "en-GB",
    "es-ES",
    "es-MX",
    "fr-FR",
    "de",
    "it",
    "pt-BR",
    "pt-PT",
    "ja",
    "ko",
]

LANGUAGE_LABELS = {
    "en-US": "English (US) - en-US",
    "en-GB": "English (UK) - en-GB",
    "es-ES": "Spanish (Spain) - es-ES",
    "es-MX": "Spanish (Mexico) - es-MX",
    "fr-FR": "French (France) - fr-FR",
    "de": "German - de",
    "it": "Italian - it",
    "pt-BR": "Portuguese (Brazil) - pt-BR",
    "pt-PT": "Portuguese (Portugal) - pt-PT",
    "ja": "Japanese - ja",
    "ko": "Korean - ko",
}

def _normalize_base_url(url: str) -> str:
    return (url or "").strip().rstrip("/")


def _extract_json(resp: requests.Response) -> Dict[str, Any]:
    try:
        return resp.json()
    except Exception:
        return {"raw": resp.text}


def _api_post(base_url: str, path: str, payload: Dict[str, Any], timeout: int) -> Tuple[int, Dict[str, Any]]:
    resp = requests.post(
        f"{base_url}{path}",
        headers={"Content-Type": "application/json"},
        data=json.dumps(payload),
        timeout=timeout,
    )
    return resp.status_code, _extract_json(resp)


def _api_get(base_url: str, path: str, timeout: int) -> Tuple[int, Dict[str, Any]]:
    resp = requests.get(f"{base_url}{path}", timeout=timeout)
    return resp.status_code, _extract_json(resp)


def _is_success(status_code: int) -> bool:
    return 200 <= status_code < 300


def _file_to_payload_entry(uploaded_file) -> Dict[str, str]:
    file_name = uploaded_file.name
    content = uploaded_file.getvalue()
    guessed_type = mimetypes.guess_type(file_name)[0] or "application/octet-stream"
    return {
        "file_name": file_name,
        "content_type": guessed_type,
        "content_base64": base64.b64encode(content).decode("utf-8"),
    }


def _init_state() -> None:
    defaults = {
        "api_base_url": "https://YOUR_HTTP_API_URL",
        "language": "en-US",
        "deck_name": "My Deck",
        "deck_mode": "existing",
        "selected_deck_id": "",
        "job_id": "",
        "image_folder_key": "",
        "language_data_key": "",
        "status_payload": {},
        "deck_payload": {},
        "upload_payload": {},
        "job_payload": {},
        "error_text": "",
        "autopoll": True,
        "show_advanced": False,
        "available_decks": [],
        "decks_load_error": "",
        "last_loaded_decks_language": "",
        "last_loaded_decks_base_url": "",
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _set_error(text: str) -> None:
    st.session_state.error_text = text


def _clear_error() -> None:
    st.session_state.error_text = ""


def _upload_images(base_url: str, language: str, deck_name: str, images, timeout: int) -> bool:
    payload = {
        "language": language,
        "deck_name": deck_name,
        "images": [_file_to_payload_entry(img) for img in images],
    }
    status_code, body = _api_post(base_url, "/upload-input-images", payload, timeout)
    st.session_state.upload_payload = {"status_code": status_code, "response": body}
    if not _is_success(status_code):
        _set_error(f"Could not upload images ({status_code}).")
        return False
    st.session_state.image_folder_key = body.get("image_folder_key", "")
    st.session_state.language_data_key = body.get("language_data_key", "")
    return True


def _create_job(base_url: str, language: str, deck_name: str, image_folder_key: str, language_data_key: str, timeout: int) -> bool:
    payload = {
        "language": language,
        "deck_name": deck_name,
        "image_folder_key": image_folder_key,
        "language_data_key": language_data_key or None,
    }
    status_code, body = _api_post(base_url, "/jobs", payload, timeout)
    st.session_state.job_payload = {"status_code": status_code, "response": body}
    if not _is_success(status_code):
        _set_error(f"Could not start generation ({status_code}).")
        return False
    st.session_state.job_id = body.get("job_id", "")
    return True


def _refresh_status(base_url: str, job_id: str, timeout: int) -> bool:
    status_code, body = _api_get(base_url, f"/jobs/{job_id}", timeout)
    st.session_state.status_payload = {"status_code": status_code, "response": body}
    if not _is_success(status_code):
        _set_error(f"Failed to fetch status ({status_code}).")
        return False
    return True


def _refresh_deck(base_url: str, job_id: str, expires_in: int, timeout: int) -> bool:
    status_code, body = _api_get(base_url, f"/decks/{job_id}?expires_in={expires_in}", timeout)
    st.session_state.deck_payload = {"status_code": status_code, "response": body}
    if not _is_success(status_code):
        _set_error(f"Failed to fetch download ({status_code}).")
        return False
    return True


def _status_from_payload() -> Tuple[str, str, bool, str]:
    response = (st.session_state.status_payload or {}).get("response", {})
    if not isinstance(response, dict):
        return "QUEUED", "-", False, ""
    return (
        response.get("status", "QUEUED"),
        response.get("current_stage") or "-",
        bool(response.get("is_finished")),
        response.get("error_message") or "",
    )


def _deck_option_label(deck: Dict[str, Any]) -> str:
    name = (deck.get("deck_name") or "Unnamed").strip()
    language = (deck.get("language") or "-").strip()
    return f"{name} ({language})"


def _load_decks_from_api(base_url: str, language: Optional[str], timeout: int) -> Tuple[List[Dict[str, Any]], str]:
    query = ""
    if language:
        query = f"?language={language}"
    try:
        status_code, body = _api_get(base_url, f"/decks{query}", timeout)
        if not _is_success(status_code):
            return [], f"HTTP {status_code}: {body}"
        decks = body.get("decks", [])
        if not isinstance(decks, list):
            return [], "Invalid response from GET /decks"
        return decks, ""
    except Exception as exc:
        return [], str(exc)


def _render_progress() -> None:
    status, stage, finished, error_message = _status_from_payload()
    stage_order = [
        "NOTES_CARDS_GENERATION",
        "IMAGE_DOWNLOAD",
        "AUDIO_GENERATION",
        "APKG_GENERATION",
    ]

    if status == "COMPLETED":
        st.success("Your deck is ready.")
        st.progress(100)
    elif status == "FAILED":
        st.error("Generation failed.")
        st.progress(100)
    else:
        if stage in stage_order:
            idx = stage_order.index(stage) + 1
            percent = int((idx / len(stage_order)) * 100)
            st.progress(percent)
        else:
            st.progress(5)
        st.info(f"Status: {status} | Stage: {stage}")

    if finished and status != "COMPLETED":
        st.warning(f"Process finished with status: {status}")
    if error_message:
        st.warning(error_message)


def _auto_load_decks_for_language(base_url: str, language: str, timeout: int) -> None:
    base_ok = bool(base_url) and "YOUR_HTTP_API_URL" not in base_url
    if not base_ok or not language:
        st.session_state.available_decks = []
        st.session_state.decks_load_error = ""
        st.session_state.last_loaded_decks_language = ""
        st.session_state.last_loaded_decks_base_url = ""
        return

    already_loaded = (
        st.session_state.last_loaded_decks_language == language
        and st.session_state.last_loaded_decks_base_url == base_url
    )
    if already_loaded:
        return

    decks, err = _load_decks_from_api(base_url, language, timeout)
    st.session_state.available_decks = decks
    st.session_state.decks_load_error = err
    st.session_state.last_loaded_decks_language = language
    st.session_state.last_loaded_decks_base_url = base_url


def main() -> None:
    st.set_page_config(page_title="AnkiGenAI", page_icon="🧠", layout="wide")
    _init_state()

    st.title("AnkiGenAI")
    st.caption("Turn photos or screenshots of your study notes into an Anki deck with audio and images.")

    with st.sidebar:
        st.header("Settings")
        st.session_state.api_base_url = _normalize_base_url(
            st.text_input("API Base URL", value=st.session_state.api_base_url)
        )
        timeout = st.slider("Request timeout (seconds)", 10, 300, 120, 10)
        expires_in = st.slider("Download link expiration (seconds)", 60, 86400, 3600, 60)
        st.session_state.autopoll = st.toggle("Automatic status updates", value=st.session_state.autopoll)
        st.session_state.show_advanced = st.toggle("Show technical panel", value=st.session_state.show_advanced)

    left, right = st.columns([1.5, 1])

    with left:
        st.subheader("1. Deck details")
        st.session_state.deck_mode = st.radio(
            "Deck mode",
            options=["existing", "new"],
            format_func=lambda x: "Use existing deck" if x == "existing" else "Create new deck",
            horizontal=True,
        )

        if st.session_state.deck_mode == "existing":
            decks = st.session_state.available_decks or []
            if decks:
                selected_id = st.selectbox(
                    "Select deck",
                    options=[d.get("deckID", "") for d in decks],
                    format_func=lambda deck_id: _deck_option_label(next((d for d in decks if d.get("deckID") == deck_id), {})),
                )
                selected = next((d for d in decks if d.get("deckID") == selected_id), {})
                st.session_state.selected_deck_id = selected.get("deckID", "")
                if selected:
                    st.session_state.deck_name = (selected.get("deck_name") or st.session_state.deck_name).strip()
                    selected_language = (selected.get("language") or "").strip()
                    if selected_language in SUPPORTED_LANGUAGE_CODES:
                        st.session_state.language = selected_language
                st.caption("The selected deck will be incremented with new cards.")
            else:
                st.info("No existing deck found for the selected language. You can create a new deck.")
        else:
            st.session_state.deck_name = st.text_input("New deck name", value=st.session_state.deck_name)

        current_language_index = SUPPORTED_LANGUAGE_CODES.index(st.session_state.language) if st.session_state.language in SUPPORTED_LANGUAGE_CODES else 0
        st.session_state.language = st.selectbox(
            "Target language",
            options=SUPPORTED_LANGUAGE_CODES,
            index=current_language_index,
            format_func=lambda code: LANGUAGE_LABELS.get(code, code),
            help="Languages supported by the current audio pipeline.",
        )
        _auto_load_decks_for_language(st.session_state.api_base_url, st.session_state.language, timeout)
        if st.session_state.decks_load_error:
            st.warning(f"Could not load existing decks: {st.session_state.decks_load_error}")

        st.subheader("2. Images")
        images = st.file_uploader(
            "Add images (png, jpg, jpeg, webp, gif)",
            type=["png", "jpg", "jpeg", "webp", "gif"],
            accept_multiple_files=True,
        )

        if images:
            total_mb = sum(f.size for f in images) / (1024 * 1024)
            st.caption(f"{len(images)} file(s) selected | {total_mb:.2f} MB")
            preview_cols = st.columns(min(3, len(images)))
            for i, image in enumerate(images[:3]):
                with preview_cols[i]:
                    st.image(image, caption=image.name, use_container_width=True)

        st.subheader("3. Generate")
        if st.button("Generate my deck", type="primary", use_container_width=True):
            _clear_error()
            base_url = st.session_state.api_base_url
            if not base_url or "YOUR_HTTP_API_URL" in base_url:
                _set_error("Set a valid API Base URL before continuing.")
            elif not st.session_state.language or not st.session_state.deck_name:
                _set_error("Fill in target language and deck name.")
            elif not images:
                _set_error("Add at least one image.")
            else:
                with st.spinner("Uploading images and starting generation..."):
                    ok_upload = _upload_images(base_url, st.session_state.language, st.session_state.deck_name, images, timeout)
                    if ok_upload:
                        ok_job = _create_job(
                            base_url,
                            st.session_state.language,
                            st.session_state.deck_name,
                            st.session_state.image_folder_key,
                            st.session_state.language_data_key,
                            timeout,
                        )
                        if ok_job:
                            _refresh_status(base_url, st.session_state.job_id, timeout)
                            st.success("Generation started successfully.")

        if st.session_state.error_text:
            st.error(st.session_state.error_text)

    with right:
        st.subheader("Progress")
        if st.session_state.job_id:
            st.caption(f"Current job: `{st.session_state.job_id}`")
        else:
            st.info("Start generation to follow progress automatically.")

        if st.session_state.status_payload:
            _render_progress()

        deck_response = (st.session_state.deck_payload or {}).get("response", {})
        if isinstance(deck_response, dict):
            download_url = deck_response.get("download_url")
            if download_url:
                st.link_button("Download deck", download_url, use_container_width=True)

        if st.session_state.autopoll and st.session_state.job_id and st.session_state.api_base_url:
            status, _, finished, _ = _status_from_payload()
            if status not in ("COMPLETED", "FAILED", "CANCELLED") and not finished:
                _refresh_status(st.session_state.api_base_url, st.session_state.job_id, timeout)
                status, _, finished, _ = _status_from_payload()
                if finished or status == "COMPLETED":
                    _refresh_deck(st.session_state.api_base_url, st.session_state.job_id, expires_in, timeout)
                time.sleep(8)
                st.rerun()

    if st.session_state.show_advanced:
        st.divider()
        st.subheader("Technical panel")
        t1, t2 = st.columns(2)
        with t1:
            st.text_input("image_folder_key", value=st.session_state.image_folder_key, disabled=True)
            st.text_input("language_data_key", value=st.session_state.language_data_key, disabled=True)
            st.text_input("job_id", value=st.session_state.job_id, disabled=True)
        with t2:
            st.caption("API responses")
            st.json(
                {
                    "upload": st.session_state.upload_payload,
                    "job": st.session_state.job_payload,
                    "status": st.session_state.status_payload,
                    "deck": st.session_state.deck_payload,
                }
            )


if __name__ == "__main__":
    main()
