import os
import shutil
from typing import Any, List, Optional, Sequence, Union

import requests
from gradio_client import Client, handle_file
from pydub import AudioSegment

from core.asr_backend.audio_preprocess import normalize_audio_volume
from core.utils import load_key, rprint
from core.utils.models import _AUDIO_REFERS_DIR

# Cache for merged reference audio path
_MERGED_SPEAKER_AUDIO_PATH: Optional[str] = None

_CLIENT: Optional[Client] = None
_CLIENT_URL: Optional[str] = None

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

    combined_audio = os.path.join(_AUDIO_REFERS_DIR, "refer_indextts2_local.wav")
    if not _merge_audio(audio_files, combined_audio):
        return None
    return combined_audio

def _get_speaker_audio(number: int, task_df) -> Union[str, Any]:
    """Resolve speaker reference audio. Returns a URL string or a file path."""
    global _MERGED_SPEAKER_AUDIO_PATH

    refer_mode = int(load_key("indextts2.refer_mode"))

    if refer_mode == 1:
        speaker_audio_url = load_key("indextts2.speaker_audio_url")
        if not isinstance(speaker_audio_url, str) or not speaker_audio_url.strip():
            raise ValueError("indextts2.refer_mode=1 requires indextts2.speaker_audio_url")
        return speaker_audio_url.strip()

    if refer_mode == 3:
        seg_path = os.path.join(_AUDIO_REFERS_DIR, f"{number}.wav")
        if not os.path.exists(seg_path):
            raise FileNotFoundError(f"Missing reference segment audio: {seg_path}. Run 'Extract reference audio' first.")
        # Normalize audio
        normalized_path = os.path.join(_AUDIO_REFERS_DIR, f"{number}_indextts2_norm.wav")
        normalize_audio_volume(seg_path, normalized_path)
        return normalized_path

    # Default: mode 2
    if _MERGED_SPEAKER_AUDIO_PATH is not None and os.path.exists(_MERGED_SPEAKER_AUDIO_PATH):
        return _MERGED_SPEAKER_AUDIO_PATH

    refer_path = _get_ref_audio(task_df)
    if not refer_path:
        raise RuntimeError("Failed to build speaker reference audio. Ensure reference segments exist (run 'Extract reference audio').")
    
    normalized_path = os.path.join(_AUDIO_REFERS_DIR, "refer_indextts2_local_norm.wav")
    normalize_audio_volume(refer_path, normalized_path)
    _MERGED_SPEAKER_AUDIO_PATH = normalized_path
    return normalized_path


def _get_client(local_url: str) -> Client:
    global _CLIENT, _CLIENT_URL
    if _CLIENT is not None and _CLIENT_URL == local_url:
        return _CLIENT
    _CLIENT = Client(local_url)
    _CLIENT_URL = local_url
    return _CLIENT


def _choose_api_name(client: Client) -> Optional[str]:
    configured = load_key("indextts2.local_api_name")
    if isinstance(configured, str) and configured.strip():
        return configured.strip()

    endpoints = getattr(client, "endpoints", None)
    if isinstance(endpoints, dict):
        for endpoint in endpoints.values():
            api_name = getattr(endpoint, "api_name", None)
            if api_name == "/gen_single":
                return api_name
        # fallback to any endpoint that looks like the synthesis entry
        for endpoint in endpoints.values():
            api_name = getattr(endpoint, "api_name", None)
            if isinstance(api_name, str) and ("gen" in api_name or "synth" in api_name or "tts" in api_name):
                return api_name

    return None


def _resolve_result_path(result: Any) -> Optional[str]:
    if result is None:
        return None
    if isinstance(result, str):
        return result
    if isinstance(result, tuple) and result:
        return _resolve_result_path(result[0])
    if isinstance(result, dict):
        # Common formats:
        # - FileData dict: {"path": "..."}
        # - Gradio update dict: {"value": "/tmp/gradio/...wav", "__type__": "update"}
        path = result.get("path") or result.get("name")
        if isinstance(path, str) and path:
            return path
        value = result.get("value")
        if isinstance(value, str) and value:
            return value
        if isinstance(value, dict):
            nested = value.get("path") or value.get("name")
            if isinstance(nested, str) and nested:
                return nested
    # FileData-like objects
    path = getattr(result, "path", None)
    if isinstance(path, str):
        return path
    return None


def _download_to_tmp(url: str, dest_path: str) -> Optional[str]:
    try:
        resp = requests.get(url, timeout=120)
        resp.raise_for_status()
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        with open(dest_path, "wb") as f:
            f.write(resp.content)
        if os.path.exists(dest_path) and os.path.getsize(dest_path) > 0:
            return dest_path
    except Exception as e:
        rprint(f"[yellow]IndexTTS-2 Local: failed to download emotion_audio_url: {e}[/yellow]")
    return None


def _normalize_vec8(vec: Any) -> List[float]:
    if not isinstance(vec, list):
        return [0.0] * 8
    out: List[float] = []
    for x in vec[:8]:
        try:
            out.append(float(x))
        except Exception:
            out.append(0.0)
    while len(out) < 8:
        out.append(0.0)
    return out


def _any_nonzero(seq: Sequence[float]) -> bool:
    return any(abs(float(x)) > 1e-9 for x in seq)

def indextts2_local_tts_for_videolingo(text: str, save_as: str, number: int, task_df):
    local_url = load_key("indextts2.local_url")
    if not local_url:
        rprint("[red]IndexTTS-2 Local URL not found in config.yaml")
        return False
    
    try:
        client = _get_client(str(local_url))
    except Exception as e:
        rprint(f"[red]Failed to connect to IndexTTS-2 Local Server at {local_url}: {e}")
        return False

    try:
        speaker_audio = _get_speaker_audio(number=number, task_df=task_df)
        prompt_arg = handle_file(speaker_audio) if os.path.exists(str(speaker_audio)) else speaker_audio

        # Emotion controls (adapted to your server's /gen_single endpoint)
        emotion_audio_url = load_key("indextts2.emotion_audio_url")
        emotion_vector = _normalize_vec8(load_key("indextts2.emotion_vector"))
        use_emotion_text = bool(load_key("indextts2.use_emotion_text"))

        emo_weight = 0.65
        try:
            ea = load_key("indextts2.emotion_alpha")
            if ea is not None and ea != "":
                emo_weight = float(ea)
        except Exception:
            pass
        emo_weight = max(0.0, min(1.0, float(emo_weight)))

        emo_ref_arg = prompt_arg
        control_method = "Same as the voice reference"

        if isinstance(emotion_audio_url, str) and emotion_audio_url.strip():
            u = emotion_audio_url.strip()
            if u.startswith("http://") or u.startswith("https://"):
                downloaded = _download_to_tmp(u, os.path.join(_AUDIO_REFERS_DIR, "emotion_ref_indextts2.wav"))
                if downloaded:
                    emo_ref_arg = handle_file(downloaded)
                    control_method = "Use emotion reference audio"
            else:
                # local path
                emo_ref_arg = handle_file(u) if os.path.exists(u) else u
                control_method = "Use emotion reference audio"
        elif _any_nonzero(emotion_vector):
            control_method = "Use emotion vectors"

        emo_text = text if use_emotion_text else ""

        api_name = _choose_api_name(client) or "/gen_single"

        result = client.predict(
            emo_control_method=control_method,
            prompt=prompt_arg,
            text=text,
            emo_ref_path=emo_ref_arg,
            emo_weight=emo_weight,
            vec1=emotion_vector[0],
            vec2=emotion_vector[1],
            vec3=emotion_vector[2],
            vec4=emotion_vector[3],
            vec5=emotion_vector[4],
            vec6=emotion_vector[5],
            vec7=emotion_vector[6],
            vec8=emotion_vector[7],
            emo_text=emo_text,
            emo_random=False,
            api_name=api_name,
        )

        result_path = _resolve_result_path(result)
        if result_path and os.path.exists(result_path):
            shutil.copy(result_path, save_as)
            return True

        rprint(f"[red]IndexTTS-2 Local returned invalid result: {result}[/red]")
        return False

    except Exception as e:
        rprint(f"[red]IndexTTS-2 Local failed: {e}")
        return False
