# GitHub Actions Groq ASR 中转站

这是 `bilibili-render-pdf` 技能的 ASR 中转组件：本地完成 Bilibili 下载与音频准备，公共 GitHub Actions 工作流在美国托管运行器上调用 Groq Whisper，私有仓库只用于临时音频和转写结果的存放与交接。

## 仓库分工

- 公共执行仓库：`dryink965/github-actions-groq-transcriber`
  - 只包含工作流和脚本，不保存字幕或 API Key。
  - 使用公开仓库的 GitHub-hosted Actions 分钟数，不计入私有仓库的 2,000 分钟额度。
- 私有中转仓库：`dryink965/groq-asr-results`
  - 只存放 `uploads/<job-id>/` 临时音频和 `transcripts/run-<run_number>-<run_id>/` 转写结果。
  - 不放置、不运行任何 Actions 工作流。

## 公共仓库配置

在公共仓库的 **Settings → Secrets and variables → Actions** 中配置：

- `GROQ_API_KEY`：调用 Groq ASR。
- `RESULT_PUSH_TOKEN`：用于检出私有中转仓库并写回转写结果；需要私有仓库写权限。

## 工作流输入

- `media_inputs`：手动调试时可直接填写 BVID、Bilibili URL 或 `yt-dlp` 支持的媒体地址。正式技能流程优先在本地下载音频，避免数据中心 IP 访问 Bilibili 时的 412 风控。
- `audio_paths`：技能自动调用时填写，每行一个私有仓库 `uploads/` 下的文件路径。工作流优先处理这些本地准备后上传的音频。
- `model`：默认 `whisper-large-v3-turbo`。
- `language`：默认 `zh`；多语言内容可填 `auto`。
- `prompt`：课程名、专有名词和术语表。

## 处理结果

结果写入私有仓库的 `transcripts/run-<run_number>-<run_id>/`：

- `*.srt`：带时间轴的字幕。
- `*.json`：Groq 分段结果。
- `relay-manifest.json`：输入音频与输出文件的对应关系。

技能的 `github_groq_relay.py` 会自动上传音频、触发公共工作流、等待完成、下载结果并清理 `uploads/<job-id>/` 下的临时音频。它不会在公共仓库提交字幕。

## 内置处理

- 音频统一转为 16 kHz 单声道 MP3；超过 Groq 25 MB 限制时自动切块并合并时间轴。
- 不依赖 Actions Artifact 配额；结果由私有仓库保存和交接。
- 密钥仅通过 GitHub Secrets 注入，脚本不会打印密钥内容。
- 公共仓库只承担 Groq ASR 中转，不作为通用代理或任意网页抓取服务。

## 注意事项

- GitHub-hosted runner 通常位于美国，但出口 IP 不保证固定。
- Bilibili 下载与音频准备应在本地完成，再通过技能上传音频。
- 若凭据曾在聊天中暴露，完成配置后应立即轮换。
