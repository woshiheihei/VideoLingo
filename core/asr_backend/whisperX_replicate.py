import base64
import io
import json
import os
import time
from typing import Any, Dict

import librosa
import soundfile as sf
import replicate
from rich import print as rprint

from core.utils import load_key


OUTPUT_LOG_DIR = "output/log"

# Historical reference (older versions of this repo used Replicate WhisperX):
# victor-upmeet/whisperx:84d2ad2d6194fe98a17d2b60bef1c7f910c46b2f6fd38996ca457afd9c8abfcb
DEFAULT_REPLICATE_MODEL = "victor-upmeet/whisperx:84d2ad2d6194fe98a17d2b60bef1c7f910c46b2f6fd38996ca457afd9c8abfcb"


def _get_replicate_token() -> str:
    token = None
    try:
        token = load_key("replicate_api_token")
    except Exception:
        token = None

    token = (token or os.environ.get("REPLICATE_API_TOKEN") or "").strip()
    if not token:
        raise ValueError(
            "Missing Replicate API token. Set `replicate_api_token` in config.yaml or set env var REPLICATE_API_TOKEN."
        )
    return token


def _slice_audio_to_wav_base64(audio_path: str, start: float, end: float) -> str:
    audio, sr = librosa.load(audio_path, sr=16000, offset=float(start), duration=float(end - start), mono=True)
    audio_buffer = io.BytesIO()
    sf.write(audio_buffer, audio, sr, format="WAV", subtype="PCM_16")
    audio_buffer.seek(0)
    return base64.b64encode(audio_buffer.read()).decode("utf-8")


def transcribe_audio_replicate(
    raw_audio_path: str,
    vocal_audio_path: str,
    start: float = None,
    end: float = None,
) -> Dict[str, Any]:
    os.makedirs(OUTPUT_LOG_DIR, exist_ok=True)

    # Mirror whisperX_302 behavior: cache per segment.
    log_file = f"{OUTPUT_LOG_DIR}/whisperx_replicate_{start}_{end}.json"
    if os.path.exists(log_file):
        with open(log_file, "r", encoding="utf-8") as f:
            return json.load(f)

    if start is None or end is None:
        raise ValueError("replicate WhisperX runtime requires start/end segment times")

    whisper_language = load_key("whisper.language")
    if whisper_language == "zh":
        # Historical behavior: Replicate WhisperX endpoint used here does not reliably support zh.
        raise ValueError(
            "Replicate WhisperX backend in this project does not support `whisper.language: zh`. "
            "Use `whisper.runtime: local` for Chinese."
        )

    token = _get_replicate_token()
    client = replicate.Client(api_token=token)

    rprint("[cyan]🎤 Transcribing audio with Replicate WhisperX...[/cyan]")

    audio_base64 = _slice_audio_to_wav_base64(vocal_audio_path, start, end)

    input_params: Dict[str, Any] = {
        "debug": False,
        "vad_onset": 0.5,
        "vad_offset": 0.363,
        "audio_file": f"data:audio/wav;base64,{audio_base64}",
        "batch_size": 64,
        "diarization": False,
        "temperature": 0,
        "align_output": True,
        "language_detection_min_prob": 0,
        "language_detection_max_tries": 5,
    }

    if "auto" not in whisper_language:
        input_params["language"] = whisper_language

    model_id = os.environ.get("WHISPERX_REPLICATE_MODEL", "").strip() or DEFAULT_REPLICATE_MODEL

    last_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            t0 = time.time()
            output = client.run(model_id, input=input_params)
            elapsed = time.time() - t0
            rprint(f"[green]✓ Replicate transcription completed in {elapsed:.2f}s[/green]")
            break
        except Exception as e:
            last_error = e
            # Small backoff; Replicate cold starts can be slow.
            sleep_s = 2 * attempt
            rprint(f"[yellow]⚠️ Replicate call failed (attempt {attempt}/3). Retrying in {sleep_s}s...[/yellow]")
            time.sleep(sleep_s)
    else:
        raise RuntimeError(
            f"Error accessing WhisperX on Replicate after retries: {last_error}. "
            "Check your Replicate token and network connectivity."
        )

    # Adjust timestamps to global timeline (segment-relative -> full audio timeline)
    if isinstance(output, dict) and "segments" in output:
        for segment in output.get("segments", []):
            if "start" in segment:
                segment["start"] += start
            if "end" in segment:
                segment["end"] += start
            for word in segment.get("words", []) or []:
                if "start" in word:
                    word["start"] += start
                if "end" in word:
                    word["end"] += start

    with open(log_file, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=4, ensure_ascii=False)

    return output
