import base64
import hashlib
import json
import os
import random
import re
import shutil
import string
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import requests


UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
UA_HEADERS = {"User-Agent": UA}
MIXIN_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43,
    5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16,
    24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59,
    6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
]
MIRROR_HOSTS = [
    "upos-sz-mirrorcoso1.bilivideo.com",
    "upos-sz-mirrorali.bilivideo.com",
    "upos-sz-mirror08c.bilivideo.com",
]
BVID_RE = re.compile(r"BV[0-9A-Za-z]{8,12}")


def parse_inputs(raw: str) -> list[str]:
    return [
        item.strip()
        for item in re.split(r"[\r\n,;]+", raw)
        if item.strip()
    ]


def is_bilibili_input(value: str) -> bool:
    if BVID_RE.fullmatch(value):
        return True
    parsed = urllib.parse.urlparse(value)
    host = (parsed.hostname or "").lower()
    return host == "bilibili.com" or host.endswith(".bilibili.com") or host == "b23.tv"


def resolve_bilibili_url(value: str) -> str:
    if BVID_RE.fullmatch(value):
        return f"https://www.bilibili.com/video/{value}/"
    parsed = urllib.parse.urlparse(value)
    if (parsed.hostname or "").lower() == "b23.tv":
        response = requests.get(
            value,
            headers=UA_HEADERS,
            allow_redirects=False,
            timeout=30,
        )
        location = response.headers.get("location")
        if location:
            return urllib.parse.urljoin(value, location)
    return value


def get_json(url: str, headers: dict) -> tuple[int, dict, str | None]:
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            return response.status, json.load(response), None
    except urllib.error.HTTPError as exc:
        body = exc.read(200).decode("utf-8", "replace")
        return exc.code, {}, f"HTTP {exc.code} {body[:100]}"
    except Exception as exc:
        return -1, {}, f"{type(exc).__name__}: {exc}"


def ladder(
    name: str,
    url: str,
    headers_list: list[dict],
    require_code_zero: bool = True,
    fatal: bool = True,
) -> dict | None:
    for headers in headers_list:
        status, payload, error = get_json(url, headers)
        if status == 200 and (
            payload.get("code") == 0 or not require_code_zero
        ):
            return payload
        if error:
            print(f"{name}: {error}")
    if fatal:
        raise RuntimeError(f"Bilibili API failed: {name}")
    return None


def dm_params() -> dict:
    def wh() -> list[int]:
        rnd = int(114 * random.random())
        return [2 * 1920 + 2 * 1080 + 3 * rnd, 4 * 1920 - 1080 + rnd, rnd]

    def off() -> list[int]:
        rnd = int(514 * random.random())
        return [3 * 10 + 2 * 10 + rnd, 4 * 10 - 4 * 10 + 2 * rnd, rnd]

    return {
        "dm_img_list": "[]",
        "dm_img_str": base64.b64encode(
            "".join(
                random.choices(string.printable, k=random.randint(16, 64))
            ).encode()
        )[:-2].decode(),
        "dm_cover_img_str": base64.b64encode(
            "".join(
                random.choices(string.printable, k=random.randint(32, 128))
            ).encode()
        )[:-2].decode(),
        "dm_img_inter": json.dumps(
            {"ds": [], "wh": wh(), "of": off()},
            separators=(",", ":"),
        ),
    }


def safe_download(
    candidates: list[str],
    destination: Path,
    headers: dict,
) -> int:
    last_error = None
    for candidate in candidates:
        try:
            request = urllib.request.Request(candidate, headers=headers)
            with urllib.request.urlopen(request, timeout=900) as response:
                with destination.open("wb") as output:
                    total = 0
                    while True:
                        chunk = response.read(1 << 20)
                        if not chunk:
                            break
                        output.write(chunk)
                        total += len(chunk)
            if total >= 1 << 16:
                return total
            last_error = f"response too small: {total} bytes"
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
    raise RuntimeError(f"All CDN candidates failed: {last_error}")


def encode_mp3(source: Path, destination: Path, duration: float) -> None:
    target_bytes = 20 * 1024 * 1024
    bitrate = int(target_bytes * 8 / max(duration, 1) / 1000)
    bitrate = max(16000, min(48000, bitrate))
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-b:a",
            f"{bitrate}k",
            str(destination),
        ],
        check=True,
    )


def bilibili_audio(
    value: str,
    out_dir: Path,
    sessdata: str,
) -> dict:
    url = resolve_bilibili_url(value)
    match = BVID_RE.search(url)
    if not match:
        raise RuntimeError(f"No BV ID found in: {value}")
    bvid = match.group(0)
    page = 1
    query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    if query.get("p"):
        try:
            page = max(1, int(query["p"][0]))
        except ValueError:
            page = 1

    try:
        urllib.request.install_opener(
            urllib.request.build_opener(urllib.request.ProxyHandler({}))
        )
    except Exception:
        pass

    status, finger, _ = get_json(
        "https://api.bilibili.com/x/frontend/finger/spi",
        {"User-Agent": UA, "Referer": "https://www.bilibili.com/"},
    )
    b3 = ""
    if status == 200:
        b3 = ((finger.get("data") or {}).get("b_3") or "")
    if not b3:
        b3 = f"{uuid.uuid4()}infoc"

    headers_plain = {"User-Agent": UA}
    headers_buvid = {"User-Agent": UA, "Cookie": f"buvid3={b3}"}
    headers_referer = {
        "User-Agent": UA,
        "Referer": "https://www.bilibili.com/",
        "Cookie": f"buvid3={b3}",
    }
    headers_login = dict(headers_referer)
    if sessdata:
        headers_login["Cookie"] = f"buvid3={b3}; SESSDATA={sessdata}"

    view = ladder(
        "view",
        f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}",
        [headers_plain, headers_buvid],
    )
    data = view["data"]
    pages = data.get("pages") or [{}]
    page_data = next(
        (item for item in pages if item.get("page") == page),
        pages[0],
    )
    cid = page_data["cid"]
    part_title = (
        page_data.get("part") or data.get("title") or bvid
    ).strip()
    title = (data.get("title") or part_title).strip()
    duration = float(page_data.get("duration") or data.get("duration") or 0)

    nav = ladder(
        "nav",
        "https://api.bilibili.com/x/web-interface/nav",
        [headers_plain, headers_buvid],
        require_code_zero=False,
    )
    wbi = (nav.get("data") or {}).get("wbi_img") or {}
    lookup = "".join(
        item.rsplit("/", 1)[1].split(".")[0]
        for item in (
            wbi.get("img_url", "a/x.1"),
            wbi.get("sub_url", "b/y.1"),
        )
    )
    mixin_key = "".join(lookup[index] for index in MIXIN_TAB)[:32]

    def playurl(qn: int, headers: dict, fnval: str = "4048") -> dict | None:
        params = {
            "bvid": bvid,
            "cid": str(cid),
            "fnval": fnval,
            "qn": str(qn),
            **dm_params(),
            "wts": str(round(time.time())),
        }
        clean = {
            key: "".join(
                char for char in str(val) if char not in "!'()*"
            )
            for key, val in sorted(params.items())
        }
        query = urllib.parse.urlencode(clean)
        w_rid = hashlib.md5(f"{query}{mixin_key}".encode()).hexdigest()
        status, payload, _ = get_json(
            "https://api.bilibili.com/x/player/wbi/playurl?"
            f"{query}&w_rid={w_rid}",
            headers,
        )
        if status == 200 and payload.get("code") == 0:
            return payload
        return None

    play = None
    if sessdata:
        play = playurl(64, headers_login)
    if play is None:
        for qn in (64, 32, 16):
            play = playurl(qn, headers_referer)
            if play is not None:
                break
    if play is None:
        play = playurl(16, headers_referer, fnval="16")
    if play is None:
        raise RuntimeError(f"Could not obtain Bilibili play URL for {bvid}")

    payload_data = play.get("data") or {}
    dash = payload_data.get("dash") or {}
    durl = payload_data.get("durl") or []
    suffix = f"-p{page}" if page > 1 else ""
    base_name = f"{bvid}{suffix}"
    temp_source = out_dir / f"{base_name}.source"
    mp3_path = out_dir / f"{base_name}.mp3"
    download_headers = {
        "User-Agent": UA,
        "Referer": "https://www.bilibili.com/",
        "Cookie": f"buvid3={b3}",
    }

    audios = dash.get("audio") or []
    if audios:
        stream = sorted(audios, key=lambda item: int(item.get("id") or 0))[0]
        base = urllib.parse.urlparse(stream["base_url"])
        path_query = base.path + (f"?{base.query}" if base.query else "")
        hosts = [base.netloc] + [
            urllib.parse.urlparse(item).netloc
            for item in (stream.get("backup_url") or [])
        ]
        hosts += MIRROR_HOSTS
        candidates = []
        seen = set()
        for host in hosts:
            if host and host not in seen:
                seen.add(host)
                candidates.append(f"https://{host}{path_query}")
        safe_download(candidates, temp_source, download_headers)
    elif durl:
        part = durl[0]
        candidates = [part.get("url")] + list(part.get("backup_url") or [])
        safe_download(
            [item for item in candidates if item],
            temp_source,
            download_headers,
        )
    else:
        raise RuntimeError(f"No downloadable audio stream for {bvid}")

    encode_mp3(temp_source, mp3_path, duration or 3600)
    temp_source.unlink(missing_ok=True)
    return {
        "input": value,
        "source": "bilibili",
        "bvid": bvid,
        "page": page,
        "title": title,
        "part_title": part_title,
        "audio": mp3_path.name,
    }


def write_bilibili_cookie_file(out_dir: Path, sessdata: str) -> Path:
    status, finger, _ = get_json(
        "https://api.bilibili.com/x/frontend/finger/spi",
        {"User-Agent": UA, "Referer": "https://www.bilibili.com/"},
    )
    b3 = ""
    if status == 200:
        b3 = ((finger.get("data") or {}).get("b_3") or "")
    if not b3:
        b3 = f"{uuid.uuid4()}infoc"
    lines = [
        "# Netscape HTTP Cookie File",
        f".bilibili.com\tTRUE\t/\tTRUE\t0\tbuvid3\t{b3}",
    ]
    if sessdata:
        lines.append(
            f".bilibili.com\tTRUE\t/\tTRUE\t0\tSESSDATA\t{sessdata}"
        )
    cookie_path = out_dir / ".bilibili-cookies.txt"
    cookie_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return cookie_path


def generic_audio(
    value: str,
    out_dir: Path,
    cookies: Path | None = None,
    referer: str | None = None,
) -> dict:
    before = {path.resolve() for path in out_dir.glob("*")}
    command = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--no-playlist",
        "--no-warnings",
    ]
    if cookies:
        command += ["--cookies", str(cookies)]
    if referer:
        command += ["--add-headers", f"Referer: {referer}"]
    command += [
        "--extract-audio",
        "--audio-format",
        "mp3",
        "--audio-quality",
        "5",
        "--postprocessor-args",
        "ffmpeg:-ac 1 -ar 16000",
        "--print",
        "after_move:filepath",
        "-o",
        str(out_dir / "%(id)s.%(ext)s"),
        value,
    ]
    result = subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True,
    )
    paths = [
        line.strip()
        for line in result.stdout.splitlines()
        if line.strip().lower().endswith(".mp3")
    ]
    if paths:
        audio_path = Path(paths[-1])
    else:
        after = {path.resolve() for path in out_dir.glob("*.mp3")}
        created = sorted(after - before)
        if not created:
            raise RuntimeError(f"yt-dlp did not produce an MP3 for {value}")
        audio_path = created[-1]
    return {
        "input": value,
        "source": "yt-dlp",
        "title": audio_path.stem,
        "audio": audio_path.name,
    }


def main() -> int:
    raw_inputs = os.environ.get("MEDIA_INPUTS", "")
    inputs = parse_inputs(raw_inputs)
    if not inputs:
        print("MEDIA_INPUTS is empty", file=sys.stderr)
        return 2
    if shutil.which("ffmpeg") is None:
        print("ffmpeg is not installed", file=sys.stderr)
        return 2

    out_dir = Path(os.environ.get("AUDIO_OUT_DIR", "audio"))
    out_dir.mkdir(parents=True, exist_ok=True)
    sessdata = os.environ.get("BILI_SESSDATA", "").strip()
    manifest = []
    failed = False

    for index, value in enumerate(inputs, 1):
        print(f"[{index}/{len(inputs)}] {value}")
        try:
            if is_bilibili_input(value):
                try:
                    item = bilibili_audio(value, out_dir, sessdata)
                except Exception as api_exc:
                    print(f"  Bilibili API failed: {api_exc}")
                    print("  Trying yt-dlp fallback...")
                    cookie_path = write_bilibili_cookie_file(
                        out_dir,
                        sessdata,
                    )
                    try:
                        item = generic_audio(
                            value,
                            out_dir,
                            cookies=cookie_path,
                            referer="https://www.bilibili.com/",
                        )
                    finally:
                        cookie_path.unlink(missing_ok=True)
            else:
                item = generic_audio(value, out_dir)
            manifest.append(item)
            print(f"  -> {item['audio']}")
        except Exception as exc:
            print(f"  FAILED: {exc}", file=sys.stderr)
            failed = True

    (out_dir / "manifest.json").write_text(
        json.dumps({"items": manifest}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
