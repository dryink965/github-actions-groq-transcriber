import json
import os
import shutil
import sys
from pathlib import Path


def parse_paths(raw: str) -> list[str]:
    return [
        item.strip()
        for item in raw.replace("\r", "\n").split("\n")
        if item.strip()
    ]


def main() -> int:
    paths = parse_paths(os.environ.get("AUDIO_PATHS", ""))
    if not paths:
        print("AUDIO_PATHS is empty", file=sys.stderr)
        return 2

    repo_root = Path("result-repo").resolve()
    uploads_root = (repo_root / "uploads").resolve()
    output_dir = Path(os.environ.get("AUDIO_OUT_DIR", "audio"))
    output_dir.mkdir(parents=True, exist_ok=True)

    manifest = []
    used_names = set()
    for index, relative in enumerate(paths, 1):
        source = (repo_root / relative).resolve()
        if uploads_root not in source.parents:
            print(f"Rejected path outside uploads/: {relative}", file=sys.stderr)
            return 2
        if not source.is_file():
            print(f"Audio file does not exist: {relative}", file=sys.stderr)
            return 2
        destination_name = source.name
        if destination_name in used_names:
            destination_name = f"{source.stem}-{index}{source.suffix}"
        used_names.add(destination_name)
        destination = output_dir / destination_name
        shutil.copy2(source, destination)
        manifest.append(
            {
                "input": relative,
                "source": "uploaded-audio",
                "title": source.stem,
                "audio": destination.name,
            }
        )
        print(f"[{index}/{len(paths)}] {relative} -> {destination.name}")

    (output_dir / "manifest.json").write_text(
        json.dumps({"items": manifest}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
