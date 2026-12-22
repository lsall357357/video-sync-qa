# Video Sync QA · 视频音画同步与成片验收

**Local video quality control for Codex and AI agents.** Measure voiceover delay and drift, check subtitles against approved text and speech timestamps, inspect visual cues and find unintended changes between video revisions. Works on exported files from any editor. No cloud upload, speech model or API key.

在剪映、Remotion、Canvas 或手绘动画导出后，直接核对成片。可以只查一条片，也可以对照原声、定稿、字幕、事件表和上个版本。结果保存在本机，包含可离线查看的 HTML 报告、带时间的抽帧和 JSON。

| Question | Evidence |
|---|---|
| Is the voice late, or was there a planned intro? | Time-aware waveform matching with explicit planned offset, window confidence and drift |
| Did the exported video change outside a requested fix? | A frame-by-frame comparison with independent permitted ranges for picture and sound |
| Did an animation leave enough reading time? | Declared readable and exit times, measured region changes, stills before and after |
| Do the captions match? | SRT, WebVTT or JSON checked against text and optional independent speech boundaries |
| Did the file survive export? | Decode checks, presentation timestamps, dimensions, duration, cadence, silence and dark or static intervals |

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

## Development

Run `python3 "$QA" setup`, then `~/.local/share/video-sync-qa/venv/bin/python -m unittest discover -s tests -v` or use an interpreter with the pinned dependencies. Tests create synthetic media in temporary directories. No project files or model downloads are needed. Optional checks use `ruff check .` and `ruff format --check .`.

Tested on Apple Silicon macOS. Other platforms require compatible binary wheels and codec support. [MIT](LICENSE) covers this project's code and documentation. [PyAV](https://pyav.org/), [FFmpeg](https://ffmpeg.org/legal.html), [NumPy](https://numpy.org/) and [Pillow](https://python-pillow.org/) retain their own licenses.
