import os
import time
from typing import Any, Dict, List, Optional, Union

import replicate
import requests
from pydub import AudioSegment

from core.asr_backend.audio_preprocess import normalize_audio_volume
from core.utils import load_key, rprint
from core.utils.models import _AUDIO_REFERS_DIR

# Cache for merged reference audio path
_MERGED_SPEAKER_AUDIO_PATH: Optional[str] = None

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

    combined_audio = os.path.join(_AUDIO_REFERS_DIR, "refer_indextts2_replicate.wav")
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
    
    normalized_path = os.path.join(_AUDIO_REFERS_DIR, "refer_indextts2_replicate_norm.wav")
    normalize_audio_volume(refer_path, normalized_path)
    _MERGED_SPEAKER_AUDIO_PATH = normalized_path
    return normalized_path

def indextts2_replicate_tts_for_videolingo(text: str, save_as: str, number: int, task_df):
    replicate_api_token = load_key("replicate_api_token")
    if not replicate_api_token:
        rprint("[red]Replicate API token not found in config.yaml")
        return False
    
    os.environ["REPLICATE_API_TOKEN"] = replicate_api_token

    speaker_audio = _get_speaker_audio(number=number, task_df=task_df)
    
    input_params = {
        "text": text,
    }

    # Handle speaker_audio: if it's a file path, open it; if it's a URL, pass it as string
    if os.path.exists(str(speaker_audio)):
        input_params["speaker_audio"] = open(speaker_audio, "rb")
    else:
        input_params["speaker_audio"] = speaker_audio

    # Optional parameters from config
    try:
        emotion_scale = load_key("indextts2.emotion_alpha") # reusing emotion_alpha as emotion_scale
        if emotion_scale is not None and emotion_scale != "":
            input_params["emotion_scale"] = float(emotion_scale)
    except Exception:
        pass

    # Note: Replicate model parameters might differ slightly from 302.ai parameters.
    # 302.ai payload: emotion_audio_url, emotion_alpha, emotion_vector, use_emotion_text
    # Replicate model: emotion_audio, emotion_scale, emotion_vector, emotion_text, randomize_emotion, etc.
    
    # Mapping emotion_audio_url
    emotion_audio_url = load_key("indextts2.emotion_audio_url")
    if isinstance(emotion_audio_url, str) and emotion_audio_url.strip():
        input_params["emotion_audio"] = emotion_audio_url.strip()

    try:
        output_url = replicate.run(
            "lucataco/indextts-2:b219b0f22f95fd97cb2c8e3bbea6827a450a7fff05674c996d83171d70b3f685",
            input=input_params
        )
        
        if output_url:
            # Download the output
            resp = requests.get(output_url, timeout=120)
            if resp.status_code == 200:
                with open(save_as, "wb") as f:
                    f.write(resp.content)
                return True
            else:
                rprint(f"[red]IndexTTS-2 Replicate download failed: HTTP {resp.status_code}")
                return False
        else:
            rprint("[red]IndexTTS-2 Replicate returned no output URL")
            return False

    except Exception as e:
        rprint(f"[red]IndexTTS-2 Replicate failed: {e}")
        return False
