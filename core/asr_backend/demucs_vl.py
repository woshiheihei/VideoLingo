import os
import torch
from rich.console import Console
from rich import print as rprint
from demucs.pretrained import get_model
from demucs.audio import save_audio
from typing import Optional
from demucs.api import Separator
from demucs.apply import BagOfModels
import gc
from core.utils.models import *


def _safe_cuda_available() -> bool:
    try:
        return bool(torch.cuda.is_available())
    except Exception:
        return False


def _select_device() -> str:
    # Prefer CUDA when it is fully functional; fall back to CPU if CUDA libs
    # are missing/misconfigured (common in partial CUDA installs).
    if _safe_cuda_available():
        try:
            _ = torch.zeros(1, device="cuda")
            return "cuda"
        except Exception:
            return "cpu"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


class PreloadedSeparator(Separator):
    def __init__(self, model: BagOfModels, shifts: int = 1, overlap: float = 0.25,
                 split: bool = True, segment: Optional[int] = None, jobs: int = 0):
        self._model, self._audio_channels, self._samplerate = model, model.audio_channels, model.samplerate
        device = _select_device()
        self.update_parameter(device=device, shifts=shifts, overlap=overlap, split=split,
                              segment=segment, jobs=jobs, progress=True, callback=None, callback_arg=None)

def demucs_audio():
    # Check if files exist and are not empty
    vocal_exists = os.path.exists(_VOCAL_AUDIO_FILE) and os.path.getsize(_VOCAL_AUDIO_FILE) > 0
    bg_exists = os.path.exists(_BACKGROUND_AUDIO_FILE) and os.path.getsize(_BACKGROUND_AUDIO_FILE) > 0
    
    if vocal_exists and bg_exists:
        rprint(f"[yellow]⚠️ {_VOCAL_AUDIO_FILE} and {_BACKGROUND_AUDIO_FILE} already exist, skip Demucs processing.[/yellow]")
        return
    
    # Clean up any corrupted files
    if os.path.exists(_VOCAL_AUDIO_FILE):
        os.remove(_VOCAL_AUDIO_FILE)
    if os.path.exists(_BACKGROUND_AUDIO_FILE):
        os.remove(_BACKGROUND_AUDIO_FILE)
    
    console = Console()
    os.makedirs(_AUDIO_DIR, exist_ok=True)
    
    console.print("🤖 Loading <htdemucs> model...")
    model = get_model('htdemucs')
    separator = PreloadedSeparator(model=model, shifts=1, overlap=0.25)
    
    console.print("🎵 Separating audio...")
    _, outputs = separator.separate_audio_file(_RAW_AUDIO_FILE)
    
    kwargs = {"samplerate": model.samplerate, "bitrate": 128, "preset": 2, 
             "clip": "rescale", "as_float": False, "bits_per_sample": 16}
    
    console.print("🎤 Saving vocals track...")
    save_audio(outputs['vocals'].cpu(), _VOCAL_AUDIO_FILE, **kwargs)
    
    console.print("🎹 Saving background music...")
    background = sum(audio for source, audio in outputs.items() if source != 'vocals')
    save_audio(background.cpu(), _BACKGROUND_AUDIO_FILE, **kwargs)
    
    # Clean up memory
    del outputs, background, model, separator
    gc.collect()
    
    console.print("[green]✨ Audio separation completed![/green]")

if __name__ == "__main__":
    demucs_audio()
