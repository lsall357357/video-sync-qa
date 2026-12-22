# video-sync-qa · 视频音画同步与成片验收

Local audio/video sync, subtitle validation, cue timing and revision comparisons.

## Install and verify

- Read [skills/video-sync-qa/SKILL.md](skills/video-sync-qa/SKILL.md) for activation and scope. Install only this skill directory.
- Use `npx skills add lsall357357/video-sync-qa --skill video-sync-qa` from the target project or the [skill ZIP](https://github.com/lsall357357/video-sync-qa/releases/latest/download/video-sync-qa.zip). For manual installation, extract into a new `video-sync-qa` folder under the host's skills directory.
- From the installed skill folder run `python3 scripts/video_qa.py doctor` to check prerequisites. Report missing components separately from installation status.
- Follow [runtime instructions](skills/video-sync-qa/references/checks.md) for setup. Use a fresh report directory. Preserve source media. Inspection does not authorize edits or publication.

## Development

Run `python3 -m unittest discover -s tests` from the repository root with the dependencies in [README.md](README.md). Keep personal data, media and local configuration out of commits and release archives.
