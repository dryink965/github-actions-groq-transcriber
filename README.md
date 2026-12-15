# GitHub Actions 通用媒体转写工具

这是一个可重复使用的 GitHub Actions 工具：每次运行时输入一个或多个 BVID、Bilibili 视频地址或 `yt-dlp` 支持的其他视频地址，工作流会在 GitHub 的美国托管运行器上准备音频、调用 Groq Whisper，并输出带时间轴的字幕文件。

## 安装

1. 新建或选择一个私有 GitHub 仓库。
2. 将本目录中的 `.github/` 和 `README.md` 放到仓库根目录并提交。
3. 在 **Settings → Secrets and variables → Actions** 中添加：
   - `GROQ_API_KEY`：必填，Groq API Key。
   - `BILIBILI_SESSDATA`：可选，Bilibili 登录 Cookie 中的 `SESSDATA` 值，用于提高受限视频成功率。
4. 打开 **Actions → Transcribe media with Groq Whisper → Run workflow**。

## 使用

`media_inputs` 支持：

- BV 号：`BV19t4y127ai`
- Bilibili 完整地址：`https://www.bilibili.com/video/BV19t4y127ai/`
- `b23.tv` 短链接
- 多个输入，用英文逗号、分号或换行分隔
- 其他公开视频地址（通过 `yt-dlp` 下载音频）

`language` 默认是 `zh`，多语言内容可填写 `auto`。`prompt` 用于提供专有名词表，可按课程内容修改。

运行完成后，结果会自动提交到仓库的 `transcripts/run-<运行编号>/`，其中包含：

- `subs/*.srt`：带时间轴的字幕
- `subs/*.json`：Groq 返回的分段数据
- `audio/manifest.json`：输入、标题和音频文件名对应关系

## 内置处理

- Bilibili 使用公开 API 和 WBI 签名获取音频，避免直接访问网页触发数据中心 IP 的 412 风控。
- Bilibili 音频自动转换为低码率、16 kHz、单声道 MP3。
- 超过 Groq 25 MB 限制的音频会自动切块，转写后再合并时间轴。
- 临时音频不进入提交历史；字幕、JSON 和清单直接提交到仓库，不依赖 Actions Artifact 存储配额。
- 密钥仅通过 GitHub Secrets 注入，脚本不会输出密钥内容。

## 注意事项

- GitHub 托管运行器通常位于美国，但 GitHub 不承诺固定美国出口 IP；如需严格固定地区，请使用美国的 self-hosted runner。
- Bilibili 可能针对部分视频要求登录或更高风控验证；此时配置 `BILIBILI_SESSDATA`，或改用美国 self-hosted runner。
- `SESSDATA` 属于敏感凭据，不要写入源码或提交到仓库。
- GitHub Actions 应作为正常的自动化构建环境使用，不应作为通用代理服务。
- 首次放入仓库后，建议先输入一个短视频验证配额与权限。
