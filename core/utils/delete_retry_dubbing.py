import os
import shutil
from typing import Dict, List


def _is_under_output(path: str) -> bool:
    norm = os.path.normpath(path)
    return norm == "output" or norm.startswith("output" + os.sep)


def _delete_file(path: str, result: Dict[str, List[str]]) -> None:
    if not _is_under_output(path):
        result["errors"].append(f"Refusing to delete outside output/: {path}")
        return
    if os.path.exists(path):
        try:
            os.remove(path)
            result["deleted_files"].append(path)
        except Exception as e:
            result["errors"].append(f"Error deleting {path}: {e}")
    else:
        result["missing"].append(path)


def _delete_dir(path: str, result: Dict[str, List[str]]) -> None:
    if not _is_under_output(path):
        result["errors"].append(f"Refusing to delete outside output/: {path}")
        return
    if os.path.isdir(path):
        try:
            shutil.rmtree(path)
            result["deleted_dirs"].append(path)
        except Exception as e:
            result["errors"].append(f"Error deleting folder {path}: {e}")
    else:
        result["missing"].append(path)


def delete_dubbing_files() -> Dict[str, List[str]]:
    """Delete the minimal set of dubbing-related cached outputs.

    Goal: allow re-running the dubbing pipeline without touching ASR/translation.
    Safe-guard: only deletes paths under output/.

    Returns a dict with deleted/missing/errors for UI display.
    """

    result: Dict[str, List[str]] = {
        "deleted_files": [],
        "deleted_dirs": [],
        "missing": [],
        "errors": [],
    }

    files_to_delete = [
        os.path.join("output", "output_dub.mp4"),
        os.path.join("output", "dub.mp3"),
        os.path.join("output", "dub.wav"),  # legacy
        os.path.join("output", "normalized_dub.wav"),
        os.path.join("output", "dub.srt"),
    ]
    dirs_to_delete = [
        os.path.join("output", "audio", "segs"),
        os.path.join("output", "audio", "tmp"),
    ]

    for file_path in files_to_delete:
        _delete_file(file_path, result)
    for dir_path in dirs_to_delete:
        _delete_dir(dir_path, result)

    return result


if __name__ == "__main__":
    r = delete_dubbing_files()
    print("Deleted files:", r["deleted_files"])
    print("Deleted dirs:", r["deleted_dirs"])
    print("Missing:", r["missing"])
    print("Errors:", r["errors"])