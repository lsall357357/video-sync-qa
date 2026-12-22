# Video Sync QA · 视频音画同步与成片验收

**Local video quality control for Codex and AI agents.** Measure voiceover delay and drift, check subtitles against approved text and speech timestamps, inspect visual cues and find unintended changes between video revisions. Works on exported files from any editor. No cloud upload, speech model or API key.

在剪映、Remotion、Canvas 或手绘动画导出后，直接核对成片。可以只查一条片，也可以对照原声、定稿、字幕、事件表和上个版本。字幕差异会定位到具体条目和时间段，附上对应实帧。长片抽帧自动分批，返修后可对照上次检查结果。

| Question | Evidence |
|---|---|
| Is the voice late, or was there a planned intro? | Time-aware waveform matching with explicit planned offset, window confidence and drift |
| Did the exported video change outside a requested fix? | A frame-by-frame comparison with independent permitted ranges for picture and sound |
| Did an animation leave enough reading time? | Declared readable and exit times, measured region changes, stills before and after |
| Do the captions match? | SRT, WebVTT or JSON checked against text and optional independent speech boundaries |
| Did the file survive export? | Decode checks, presentation timestamps, dimensions, duration, cadence, silence and dark or static intervals |

**[下载技能 ZIP](https://github.com/lsall357357/video-sync-qa/releases/latest/download/video-sync-qa.zip)**　·　[配套技能 · 本地配音助手](https://github.com/lsall357357/local-narration-studio)　·　[Agent 安装说明](AGENTS.md)

## 安装 Skill · Install

有 Node.js 时，在目标项目目录运行以下命令，选择使用的 Agent。

```sh
npx skills add lsall357357/video-sync-qa --skill video-sync-qa
```

**豆包 / WorkBuddy 对话安装**　可复制下面这句话给支持安装本地技能的助手。

> 请从 https://github.com/lsall357357/video-sync-qa/tree/main/skills/video-sync-qa 安装 视频音画同步与成片验收（video-sync-qa），检查运行环境并告诉我是否可用。如果当前环境无法直接安装，请给我技能 ZIP 下载地址和手动导入步骤。

**手动导入**　支持上传技能的客户端可使用上方 ZIP，包内根目录含 `SKILL.md`。仅支持解压安装时，将内容解压到技能目录下名为 `video-sync-qa` 的子文件夹。运行时需允许执行本地脚本。验收需要 Python 和 PyAV、NumPy、Pillow。可用 setup 在独立环境安装依赖。

## Install as a skill · 安装

Ask Codex with access to this repository.

```text
Use $skill-installer to install https://github.com/lsall357357/video-sync-qa/tree/main/skills/video-sync-qa
```

Example requests

> 用 $video-sync-qa 验收这条片子。片头留了 1.5 秒，核对后面有没有越播越慢。

> 对比这两个版本。只改了第 12 到 15 秒的图解，声音应该完全保留。列出其他地方的变化。

> Check this export against the original voiceover and captions. Show the frames around the first product reveal.

## Standalone CLI · 命令行

Use Python 3.12–3.14 with pip and venv, or Python 3.9+ with uv. Setup installs pinned PyAV, NumPy and Pillow wheels in an isolated environment when needed. The PyAV wheel supplies the media libraries. Audits run offline.

```sh
git clone https://github.com/lsall357357/video-sync-qa.git
cd video-sync-qa
QA="$PWD/skills/video-sync-qa/scripts/video_qa.py"
python3 "$QA" setup
python3 "$QA" audit final.mp4 --reference narration.wav --captions captions.srt --script script.txt --out review-01
```

Open `review-01/index.html`. For a delivery alone, run `python3 "$QA" audit final.mp4 --out review-02`. With no approved sound to compare, sync is marked for review. For an intentionally silent video add `--silent`.

只检查现有素材，原片和参考文件保持不变。缺少参考音时仍可查解码、时长、黑场、长时间静帧等问题。机器检查通过只适用于报告里列出的项目。区域变化需要结合画面确认，不能单凭声音相关性判断口型、叙事关系或文字可读性。

See [CLI, thresholds and evidence formats](skills/video-sync-qa/references/checks.md) and [agent review instructions](skills/video-sync-qa/SKILL.md). Reports can contain film frames, filenames and excerpts. Keep them private.

## Optional timeline · 可选的配音时间轴

Pass the current narration as `--reference`. The auditor discovers a matching `*.timeline.json` beside it, checks the audio fingerprint and can reuse display text and measured speech times. It always decodes the delivery. A time-shifted pickup requires the parent recording and explicit edit ranges. See [handoff and recheck](skills/video-sync-qa/references/checks.md#timeline-handoff).

可独立验收任意来源的成片。使用 [Local Narration Studio](https://github.com/lsall357357/local-narration-studio) 或兼容工具生成配音时，AI 可以沿用对应的时间轴。没有时间轴也可直接使用录音、SRT、WebVTT、文稿或转写。

## Development

Run `python3 "$QA" setup`, then `~/.local/share/video-sync-qa/venv/bin/python -m unittest discover -s tests -v` or use an interpreter with the pinned dependencies. Tests create synthetic media in temporary directories. For the optional end-to-end handoff test, set `NARRATION_STUDIO_CLI` to the absolute path of the producer’s `studio.py` and make FFmpeg available. No project files or model downloads are needed. Optional checks use `ruff check .` and `ruff format --check .`.

Tested on Apple Silicon macOS. Other platforms require compatible binary wheels and codec support. [MIT](LICENSE) covers this project's code and documentation. [PyAV](https://pyav.org/), [FFmpeg](https://ffmpeg.org/legal.html), [NumPy](https://numpy.org/) and [Pillow](https://python-pillow.org/) retain their own licenses.
