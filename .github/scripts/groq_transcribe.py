import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import requests


DEFAULT_PROMPT = (
    "这是一门数学课程。术语表：共轭函数、勒让德变换、全微分、偏导数、"
    "次梯度、Fenchel 共轭、支撑超平面、下半连续、凸集、仿射函数。"
)
MAX_GROQ_BYTES = 24 * 1024 * 1024
CHUNK_SECONDS = 900


def format_timestamp(seconds: float) -> str:
    millis = int(round(seconds * 1000))
    hours, remainder = divmod(millis, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    secs, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def build_srt(segments: list[dict]) -> str:
    blocks = []
    for index, segment in enumerate(segments, 1):
        text = (segment.get("text") or "").strip()
        if not text:
            continue
        blocks.append(
            f"{index}\n"
            f"{format_timestamp(segment['start'])} --> "
            f"{format_timestamp(segment['end'])}\n"
            f"{text}"
        )
    return "\n\n".join(blocks) + "\n"


def probe_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=nw=1:nk=1",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return float(result.stdout.strip())


def prepare_chunks(audio_path: Path, work_dir: Path) -> list[tuple[Path, float]]:
    if audio_path.stat().st_size <= MAX_GROQ_BYTES:
        return [(audio_path, 0.0)]

    chunk_pattern = work_dir / f"{audio_path.stem}-%03d.mp3"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(audio_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-b:a",
            "32k",
            "-f",
            "segment",
            "-segment_time",
            str(CHUNK_SECONDS),
            "-reset_timestamps",
            "1",
            str(chunk_pattern),
        ],
        check=True,
    )

    chunks = sorted(work_dir.glob(f"{audio_path.stem}-[0-9][0-9][0-9].mp3"))
    if not chunks:
        raise RuntimeError(f"Failed to split oversized audio: {audio_path}")

    result = []
    offset = 0.0
    for chunk in chunks:
        result.append((chunk, offset))
        offset += probe_duration(chunk)
    return result


def request_segments(
    audio_path: Path,
    api_key: str,
    model: str,
    api_url: str,
    language: str,
    prompt: str,
) -> list[dict]:
    data = {
        "model": model,
        "response_format": "verbose_json",
        "temperature": "0",
    }
    if language and language.lower() != "auto":
        data["language"] = language
    if prompt.strip():
        data["prompt"] = prompt.strip()

    last_error = None
    for attempt in range(1, 6):
        started = time.time()
        with audio_path.open("rb") as handle:
            files = {"file": (audio_path.name, handle, "audio/mpeg")}
            try:
                response = requests.post(
                    api_url,
                    headers={"Authorization": f"Bearer {api_key}"},
                    data=data,
                    files=files,
                    timeout=1800,
                )
            except requests.RequestException as exc:
                last_error = str(exc)
                print(
                    f"[{audio_path.name}] attempt {attempt}: {last_error}",
                    flush=True,
                )
                time.sleep(10 * attempt)
                continue

        elapsed = time.time() - started
        if response.status_code == 200:
            payload = response.json()
            segments = payload.get("segments") or []
            if not segments:
                text = (payload.get("text") or "").strip()
                if not text:
                    raise RuntimeError("Groq returned neither segments nor text")
                segments = [{"start": 0, "end": 0, "text": text}]
            print(
                f"[{audio_path.name}] OK in {elapsed:.1f}s "
                f"({len(segments)} segments)",
                flush=True,
            )
            return [
                {
                    "start": float(item.get("start") or 0),
                    "end": float(item.get("end") or item.get("start") or 0),
                    "text": item.get("text") or "",
                }
                for item in segments
            ]

        last_error = f"HTTP {response.status_code}: {response.text[:500]}"
        print(
            f"[{audio_path.name}] attempt {attempt}: {last_error}",
            flush=True,
        )
        if response.status_code in (429, 500, 502, 503, 504):
            time.sleep(min(60, 5 * attempt))
        else:
            time.sleep(3)
    raise RuntimeError(f"Transcription failed for {audio_path}: {last_error}")


def transcribe_file(
    audio_path: Path,
    out_dir: Path,
    api_key: str,
    model: str,
    api_url: str,
    language: str,
    prompt: str,
) -> None:
    all_segments = []
    raw_payloads = []
    with tempfile.TemporaryDirectory(prefix=f"groq-{audio_path.stem}-") as temp:
        for chunk_path, offset in prepare_chunks(audio_path, Path(temp)):
            segments = request_segments(
                chunk_path,
                api_key,
                model,
                api_url,
                language,
                prompt,
            )
            for segment in segments:
                all_segments.append(
                    {
                        "start": segment["start"] + offset,
                        "end": segment["end"] + offset,
                        "text": segment["text"],
                    }
                )
            raw_payloads.append(
                {
                    "file": chunk_path.name,
                    "offset": offset,
                    "segments": segments,
                }
            )

    srt_path = out_dir / f"{audio_path.stem}.srt"
    srt_path.write_text(build_srt(all_segments), encoding="utf-8")
    srt_path.with_suffix(".json").write_text(
        json.dumps(
            {"source": audio_path.name, "chunks": raw_payloads},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(
        f"[{audio_path.name}] wrote {srt_path} ({len(all_segments)} segments)",
        flush=True,
    )


def main() -> int:
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        print("GROQ_API_KEY is not set", file=sys.stderr)
        return 2
    if not sys.argv[1:]:
        print(
            "usage: groq_transcribe.py audio.mp3 [audio2.mp3 ...]",
            file=sys.stderr,
        )
        return 2

    base_url = os.environ.get(
        "GROQ_BASE_URL", "https://api.groq.com/openai/v1"
    ).rstrip("/")
    api_url = f"{base_url}/audio/transcriptions"
    model = os.environ.get("GROQ_MODEL", "whisper-large-v3-turbo")
    language = os.environ.get("GROQ_LANGUAGE", "zh").strip()
    prompt = os.environ.get("GROQ_PROMPT", DEFAULT_PROMPT)
    out_dir = Path(os.environ.get("GROQ_OUT_DIR", "subs"))
    out_dir.mkdir(parents=True, exist_ok=True)

    failed = False
    for item in sys.argv[1:]:
        audio_path = Path(item)
        if not audio_path.exists():
            print(f"Audio file does not exist: {audio_path}", file=sys.stderr)
            failed = True
            continue
        try:
            transcribe_file(
                audio_path,
                out_dir,
                api_key,
                model,
                api_url,
                language,
                prompt,
            )
        except Exception as exc:
            print(f"[{audio_path.name}] FAILED: {exc}", file=sys.stderr)
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
