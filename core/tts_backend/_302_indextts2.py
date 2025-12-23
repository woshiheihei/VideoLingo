import http.client
import json
import os
import time
from typing import Any, Dict, List, Optional

import requests
from pydub import AudioSegment

from core.asr_backend.audio_preprocess import normalize_audio_volume
from core.utils import load_key, rprint
from core.utils.models import _AUDIO_REFERS_DIR

# Cache uploaded reference URLs to avoid re-uploading for every segment
_UPLOADED_SPEAKER_URL: Optional[str] = None
_UPLOADED_SPEAKER_URL_BY_NUMBER: Dict[int, str] = {}


def _upload_file_to_302(file_path: str, api_key: str) -> Optional[str]:
    url = "https://api.302.ai/302/upload-file"
    with open(file_path, "rb") as f:
        files = [("file", (os.path.basename(file_path), f, "application/octet-stream"))]
        headers = {"Authorization": f"Bearer {api_key}"}
        resp = requests.post(url, headers=headers, files=files, timeout=120)
    if resp.status_code != 200:
        rprint(f"[red]IndexTTS-2 upload failed: HTTP {resp.status_code} {resp.text}")
        return None
    data = resp.json()
    if data.get("code") == 200:
        return data.get("data")
    rprint(f"[red]IndexTTS-2 upload failed: {data}")
    return None


def _merge_audio(files: List[str], output: str) -> bool:
    try:
        combined = AudioSegment.empty()
        silence = AudioSegment.silent(duration=100)
        for file in files:
            audio = AudioSegment.from_wav(file)
            combined += audio + silence
        combined += silence
        combined.export(output, format="wav", parameters=["-acodec", "pcm_s16le", "-ar", "16000", "-ac", "1"])
        return os.path.getsize(output) > 0
    except Exception as e:
        rprint(f"[red]IndexTTS-2 merge audio failed: {e}")
        return False


def _get_ref_audio(task_df, min_duration: float = 8.0, max_duration: float = 14.5) -> Optional[str]:
    """Create a short speaker reference audio by merging early segments (like F5-TTS logic)."""
    duration = 0.0
    selected_rows = []
    for _, row in task_df.iterrows():
        current_duration = float(row["duration"])
        if current_duration + duration > max_duration:
            continue
        selected_rows.append(row)
        duration += current_duration
        if min_duration < duration < max_duration:
            break

    if not selected_rows:
        return None

    audio_files = [os.path.join(_AUDIO_REFERS_DIR, f"{int(row['number'])}.wav") for row in selected_rows]
    missing = [p for p in audio_files if not os.path.exists(p)]
    if missing:
        rprint(f"[red]IndexTTS-2 reference segments missing: {missing[:3]}{'...' if len(missing) > 3 else ''}")
        return None

    combined_audio = os.path.join(_AUDIO_REFERS_DIR, "refer_indextts2.wav")
    if not _merge_audio(audio_files, combined_audio):
        return None
    return combined_audio


def _build_payload(text: str, speaker_audio_url: str) -> Dict[str, Any]:
    """Build request payload following 302.ai IndexTTS-2 docs."""
    payload: Dict[str, Any] = {
        "text": text,
        "speaker_audio_url": speaker_audio_url,
    }

    emotion_audio_url = load_key("indextts2.emotion_audio_url")
    if isinstance(emotion_audio_url, str) and emotion_audio_url.strip():
        payload["emotion_audio_url"] = emotion_audio_url.strip()

    # Optional emotion alpha
    try:
        emotion_alpha = load_key("indextts2.emotion_alpha")
        if emotion_alpha is not None and emotion_alpha != "":
            payload["emotion_alpha"] = float(emotion_alpha)
    except Exception:
        pass

    # Optional emotion vector (8-dim)
    try:
        emotion_vector = load_key("indextts2.emotion_vector")
        if isinstance(emotion_vector, list) and len(emotion_vector) == 8:
            payload["emotion_vector"] = [float(x) for x in emotion_vector]
    except Exception:
        pass

    # Optional use_emotion_text
    try:
        use_emotion_text = load_key("indextts2.use_emotion_text")
        if isinstance(use_emotion_text, bool):
            payload["use_emotion_text"] = use_emotion_text
    except Exception:
        pass

    return payload


def _create_task(api_key: str, payload: Dict[str, Any]) -> Optional[str]:
    conn = http.client.HTTPSConnection("api.302.ai")
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    conn.request("POST", "/302/index_tts2/task", json.dumps(payload), headers)
    res = conn.getresponse()
    data = json.loads(res.read().decode("utf-8"))
    task_id = data.get("task_id")
    if not task_id:
        rprint(f"[red]IndexTTS-2 create task failed: {data}")
        return None
    return task_id


def _poll_task(api_key: str, task_id: str, save_path: str, poll_interval: float = 2.0, timeout_s: float = 180.0) -> bool:
    headers = {"Authorization": f"Bearer {api_key}"}
    start = time.time()
    while True:
        if time.time() - start > timeout_s:
            rprint(f"[red]IndexTTS-2 task timed out: {task_id}")
            return False

        resp = requests.get(
            "https://api.302.ai/302/index_tts2/task",
            headers=headers,
            params={"task_id": task_id},
            timeout=60,
        )
        if resp.status_code != 200:
            rprint(f"[yellow]IndexTTS-2 query task HTTP {resp.status_code}: {resp.text}")
            time.sleep(poll_interval)
            continue

        status_data = resp.json()
        state = status_data.get("state")

        if state == "SUCCESS":
            audio_url = status_data.get("audio_url")
            if not audio_url:
                rprint(f"[red]IndexTTS-2 SUCCESS but missing audio_url: {status_data}")
                return False
            audio_resp = requests.get(audio_url, timeout=120)
            if audio_resp.status_code != 200:
                rprint(f"[red]IndexTTS-2 download failed: HTTP {audio_resp.status_code}")
                return False
            with open(save_path, "wb") as f:
                f.write(audio_resp.content)
            return True

        if state == "FAILURE":
            rprint(f"[red]IndexTTS-2 task failed: {status_data.get('error') or status_data}")
            return False

        time.sleep(poll_interval)


def _get_speaker_audio_url(api_key: str, number: int, task_df) -> str:
    """Resolve speaker reference audio URL based on indextts2.refer_mode.

    Modes mirror gpt_sovits:
    1: Use user-provided reference audio URL (indextts2.speaker_audio_url)
    2: Use merged early segments from video as reference (cached)
    3: Use per-segment reference audio (upload each segment, cached)
    """
    global _UPLOADED_SPEAKER_URL

    refer_mode = int(load_key("indextts2.refer_mode"))

    if refer_mode == 1:
        speaker_audio_url = load_key("indextts2.speaker_audio_url")
        if not isinstance(speaker_audio_url, str) or not speaker_audio_url.strip():
            raise ValueError("indextts2.refer_mode=1 requires indextts2.speaker_audio_url")
        return speaker_audio_url.strip()

    if refer_mode == 3:
        if number in _UPLOADED_SPEAKER_URL_BY_NUMBER:
            return _UPLOADED_SPEAKER_URL_BY_NUMBER[number]
        seg_path = os.path.join(_AUDIO_REFERS_DIR, f"{number}.wav")
        if not os.path.exists(seg_path):
            raise FileNotFoundError(f"Missing reference segment audio: {seg_path}. Run 'Extract reference audio' first.")
        normalized = normalize_audio_volume(seg_path, os.path.join(_AUDIO_REFERS_DIR, f"{number}_indextts2_norm.wav"))
        uploaded = _upload_file_to_302(normalized, api_key)
        if not uploaded:
            raise RuntimeError("Failed to upload speaker reference audio for IndexTTS-2")
        _UPLOADED_SPEAKER_URL_BY_NUMBER[number] = uploaded
        return uploaded

    # Default: mode 2
    if _UPLOADED_SPEAKER_URL is not None:
        return _UPLOADED_SPEAKER_URL

    refer_path = _get_ref_audio(task_df)
    if not refer_path:
        raise RuntimeError("Failed to build speaker reference audio. Ensure reference segments exist (run 'Extract reference audio').")
    normalized = normalize_audio_volume(refer_path, os.path.join(_AUDIO_REFERS_DIR, "refer_indextts2_norm.wav"))
    uploaded = _upload_file_to_302(normalized, api_key)
    if not uploaded:
        raise RuntimeError("Failed to upload speaker reference audio for IndexTTS-2")
    _UPLOADED_SPEAKER_URL = uploaded
    return uploaded


def indextts2_tts_for_videolingo(text: str, save_as: str, number: int, task_df):
    api_key = load_key("indextts2.302_api")
    speaker_audio_url = _get_speaker_audio_url(api_key=api_key, number=number, task_df=task_df)
    payload = _build_payload(text=text, speaker_audio_url=speaker_audio_url)
    task_id = _create_task(api_key=api_key, payload=payload)
    if not task_id:
        return False
    return _poll_task(api_key=api_key, task_id=task_id, save_path=save_as)
