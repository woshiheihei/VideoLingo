import os
import platform
import subprocess

import cv2
import numpy as np
from rich.console import Console

from core._1_ytdlp import find_video_files
from core.asr_backend.audio_preprocess import normalize_audio_volume
from core.utils import *
from core.utils.models import *

console = Console()

DUB_VIDEO = "output/output_dub.mp4"
DUB_SUB_FILE = 'output/dub.srt'
DUB_AUDIO = 'output/dub.mp3'

TRANS_FONT_SIZE = 22
TRANS_FONT_NAME = 'Arial'
if platform.system() == 'Linux':
    TRANS_FONT_NAME = 'NotoSansCJK-Regular'
if platform.system() == 'Darwin':
    TRANS_FONT_NAME = 'Arial Unicode MS'

def merge_video_audio():
    """Merge video and audio, and reduce video volume"""
    VIDEO_FILE = find_video_files()
    background_file = _BACKGROUND_AUDIO_FILE
    
    # Normalize dub audio
    normalized_dub_audio = 'output/normalized_dub.wav'
    normalize_audio_volume(DUB_AUDIO, normalized_dub_audio)
    
    # Merge video and audio with translated subtitles
    video = cv2.VideoCapture(VIDEO_FILE)
    TARGET_WIDTH = int(video.get(cv2.CAP_PROP_FRAME_WIDTH))
    TARGET_HEIGHT = int(video.get(cv2.CAP_PROP_FRAME_HEIGHT))
    video.release()
    rprint(f"[bold green]Video resolution: {TARGET_WIDTH}x{TARGET_HEIGHT}[/bold green]")
    
    # Subtitle burn-in selection
    try:
        burn_mode = load_key("subtitle_burn_mode")
    except Exception:
        burn_mode = 'translated' if load_key("burn_subtitles") else 'none'

    subtitle_filter = ""
    if burn_mode != 'none':
        sub_file = None
        if burn_mode == 'translated':
            # Prefer dub-aligned subtitles; fallback to translation if missing
            sub_file = DUB_SUB_FILE if os.path.exists(DUB_SUB_FILE) else os.path.join(_OUTPUT_DIR, 'trans.srt')
        elif burn_mode == 'source':
            sub_file = os.path.join(_OUTPUT_DIR, 'src.srt')
        elif burn_mode == 'both':
            # Use two-line combined SRT generated earlier (original timeline)
            # Prefer Source+Translation ordering
            combined = os.path.join(_OUTPUT_DIR, 'src_trans.srt')
            alt_combined = os.path.join(_OUTPUT_DIR, 'trans_src.srt')
            sub_file = combined if os.path.exists(combined) else alt_combined

        if sub_file and os.path.exists(sub_file):
            subtitle_filter = f",subtitles={sub_file}"
        else:
            rprint(f"[bold yellow]Subtitle file for burn mode '{burn_mode}' not found; skipping burn-in.[/bold yellow]")
    
    if os.path.exists(background_file):
        cmd = [
            'ffmpeg', '-y', '-i', VIDEO_FILE, '-i', background_file, '-i', normalized_dub_audio,
            '-filter_complex',
            f'[0:v]scale={TARGET_WIDTH}:{TARGET_HEIGHT}:force_original_aspect_ratio=decrease,'
            f'pad={TARGET_WIDTH}:{TARGET_HEIGHT}:(ow-iw)/2:(oh-ih)/2'
            f'{subtitle_filter}[v];'
            f'[1:a][2:a]amix=inputs=2:duration=first:dropout_transition=3[a]'
        ]
    else:
        rprint("[bold yellow]Warning: Background audio file not found. Using only dubbed audio.[/bold yellow]")
        cmd = [
            'ffmpeg', '-y', '-i', VIDEO_FILE, '-i', normalized_dub_audio,
            '-filter_complex',
            f'[0:v]scale={TARGET_WIDTH}:{TARGET_HEIGHT}:force_original_aspect_ratio=decrease,'
            f'pad={TARGET_WIDTH}:{TARGET_HEIGHT}:(ow-iw)/2:(oh-ih)/2'
            f'{subtitle_filter}[v]',
            '-map', '[v]', '-map', '1:a'
        ]

    if load_key("ffmpeg_gpu"):
        rprint("[bold green]Using GPU acceleration...[/bold green]")
        if os.path.exists(background_file):
            cmd.extend(['-map', '[v]', '-map', '[a]', '-c:v', 'h264_nvenc'])
        else:
            # cmd already has -map [v] -map 1:a
            cmd.extend(['-c:v', 'h264_nvenc'])
    else:
        if os.path.exists(background_file):
            cmd.extend(['-map', '[v]', '-map', '[a]'])
        # else cmd already has -map [v] -map 1:a
    
    cmd.extend(['-c:a', 'aac', '-b:a', '96k', DUB_VIDEO])
    
    subprocess.run(cmd)
    rprint(f"[bold green]Video and audio successfully merged into {DUB_VIDEO}[/bold green]")

if __name__ == '__main__':
    merge_video_audio()
