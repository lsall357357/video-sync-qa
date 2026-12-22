"""Local HTML evidence. No CDN, script, external font or media upload."""

import json
from html import escape


def write(out, r):
    (out / "report.json").write_text(
        json.dumps(r, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )

    def stamp(t):
        if t is None:
            return "—"
        minutes, ms = divmod(round(abs(t) * 1000), 60000)
        return ("−" if t < 0 else "") + f"{minutes:02d}:{ms / 1000:06.3f}"

    status = r["status"]
    video = r.get("video", {})
    vsize = " × ".join(map(str, video.get("size", [])))
    alignment = r.get("alignment", [])
    reliable = [a for a in alignment if a["reliable"]]
    maximum = max((abs(a["residual_ms"]) for a in reliable), default="—")
    issues = r["issues"]
    check_names = {
        "hashes": "输入指纹",
        "timeline": "配音时间轴",
        "timeline_text": "时间轴原文比对",
        "timeline_times": "配音时点参考",
        "lock": "锁定版本",
        "video_decode": "逐帧解码",
        "audio_decode": "音频解码",
        "voice_windows": "分段旁白对齐",
        "caption_timing": "字幕时间",
        "script": "正文比对",
        "speech_times": "旁白时点",
        "event_plan": "画面事件",
        "roi_motion": "区域变化",
        "revision": "返修对比",
    }
    labels = {
        "PASS": "已执行的机器检查通过",
        "REVIEW": "有疑点待复核",
        "FAIL": "检测到不符合项",
        "INCOMPLETE": "检查未完成",
    }
    parts = [
        f'''<!doctype html><html lang="zh"><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self'; style-src 'unsafe-inline'">
<title>{status} · Video Sync QA</title>
<style>
*{{box-sizing:border-box}}body{{max-width:1200px;margin:3% auto;padding:0 4% 4%;background:#fafaf7;color:#152c32;font:15px/1.6 system-ui,sans-serif}}header,figcaption{{display:flex;justify-content:space-between;gap:1em;flex-wrap:wrap}}header{{padding:1em 0;border-bottom:2px solid}}a{{color:#176158}}h1{{font-size:clamp(32px,5vw,58px);margin:.4em 0}}h2{{font-size:19px;margin:1.7em 0 .6em}}.PASS{{color:#126552}}.FAIL,.INCOMPLETE,.ERROR{{color:#b02831}}.REVIEW{{color:#935000}}
section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(285px,100%),1fr));gap:1.3em}}figure{{margin:0}}figure.pair{{grid-column:1/-1}}img{{width:100%;max-height:480px;object-fit:contain;background:#e2e6e5;display:block}}figcaption,small{{font:13px/1.8 ui-monospace,monospace;overflow-wrap:anywhere}}p,td{{overflow-wrap:anywhere}}table{{min-width:590px;width:100%;border-collapse:collapse;text-align:left;font-variant-numeric:tabular-nums}}td,th{{padding:.55em;border-bottom:1px solid #ccd4d1;vertical-align:top}}summary{{cursor:pointer}}.scroll{{overflow:auto;max-height:420px}}.bar{{display:flex;height:26px;gap:1px}}.bar a{{flex:1;background:#2f8173}}.bar .bad{{background:#bc3737}}.bar .weak{{background:#d39940}}.note{{color:#485b61}}
</style><header><b>VIDEO SYNC QA　/　成片验收</b><a href="report.json">JSON ↗</a></header>
<p>{escape(r["name"])}</p>
<h1 class="{status}">{status} <span style="font-size:.42em">{labels[status]}</span></h1>
<p>{vsize}　 {video.get("fps", "—")} fps　 {video.get("frames", "—")} frames　 {stamp(video.get("end"))}　 ·　{len(issues)} 项发现</p>
<p class="note">未提供的证据不计入通过项。连续观看与听审需单独记录。</p>
<small>{escape(" · ".join(check_names[c] for c in r["checks"]))}</small>'''
    ]
    if "timeline" in r["checks"]:
        sheet = r["timeline"]
        parts.append(
            f"<p>配音时间轴 · {sheet['count']} 条，{sheet['measured']} 条带语音时点。估算时点仅用于制作参考。</p>"
        )
    if r.get("recheck"):
        check = r["recheck"]
        summary = (
            f"同一位置仍存在 {len(check['repeated'])} 项，本次未见 {len(check['no_longer_seen'])} 项，新出现 {len(check['new'])} 项"
            if check["comparable"]
            else "两次检查范围不一致"
        )
        parts.append(f"<p>复验 · {summary}</p>")
    if issues:
        parts.append(
            '<h2>问题定位 · Findings</h2><div class="scroll"><table><tr><th>级别</th><th>时间</th><th>检查项</th><th>证据</th></tr>'
        )
        for i in sorted(
            issues, key=lambda i: ({"ERROR": 0, "FAIL": 1, "REVIEW": 2}[i["level"]], i["at"] or 0)
        ):
            details = " · ".join(
                f"{k}={v}" for k, v in i.items() if k not in ("at", "level", "code")
            )
            proof = f'<a href="{escape(i["frame"])}">查看实帧</a>　' if i.get("frame") else ""
            parts.append(
                f'<tr><td class="{i["level"]}">{i["level"]}</td><td>{stamp(i["at"])}</td><td>{escape(i["code"])}</td><td>{proof}{escape(details)}</td></tr>'
            )
        parts.append("</table></div>")
    if alignment:
        parts.append(
            f'<h2>旁白对齐 · Voice timing</h2><p>计划起点 {r["parameters"]["offset"]} s　匹配可信 {len(reliable)}/{len(alignment)}　最大绝对偏移 {maximum} ms</p><div class="bar">'
        )
        for a in alignment:
            if a.get("coverage") == "quiet_tail":
                parts.append(
                    f'<a style="background:#869799" title="{stamp(a["at"])} · 静音尾部，前一语音段已复核"></a>'
                )
                continue
            color = (
                "weak"
                if not a["reliable"]
                else ("bad" if abs(a["residual_ms"]) > r["parameters"]["tolerance"] * 1000 else "")
            )
            parts.append(
                f'<a class="{color}" title="{stamp(a["at"])} · {a["residual_ms"]} ms · r={a["correlation"]}"></a>'
            )
        parts.append(
            "</div><small>按检测窗口排列，静音跳过。绿为容差内，红为超限，黄为存疑。正值表示声音偏晚。</small>"
        )
    if r.get("captions"):
        caps = r["captions"]
        script = (
            "已比对正文"
            if "script" in r["checks"]
            else ("已比对时间轴原文" if "timeline_text" in r["checks"] else "未比对正文")
        )
        parts.append(
            f"<h2>外挂字幕 · Captions</h2><p>{caps['count']} 条　{script}　有语音时间参考的字幕 {len(caps['speech_deltas'])} 条</p>"
        )
    if not r.get("events") and not r["parameters"]["silent"]:
        parts.append("<p class='note'>未提供画面事件表，未核对旁白所指的对象是否按时出现。</p>")
    if r.get("events"):
        parts.append(
            '<h2>画面时点 · Visual cues</h2><div class="scroll"><table><tr><th>事件</th><th>旁白</th><th>计划出现</th><th>区域变化</th><th>外部记录初现</th><th>计划可读时长</th><th>依据</th></tr>'
        )
        for e in r["events"]:
            parts.append(
                f"<tr><td>{escape(e['id'])}</td><td>{stamp(e['cue'])}</td><td>{stamp(e['appear'])}</td><td>{stamp(e.get('change_at'))}</td><td>{stamp(e.get('first_visible'))}</td><td>{e.get('hold', '—')}</td><td>{escape(str(e['reason']))}</td></tr>"
            )
        parts.append(
            "</table></div><small>画面区域的像素变化用于定位。文字和图解实际可读的时刻请结合抽帧判断。</small>"
        )
    if "revision" in r["checks"]:
        parts.append(
            f"<h2>返修范围 · Revisions</h2><p>范围外画面变化 {len(r.get('outside_edits', []))} 段　声音变化 {len(r.get('outside_audio', []))} 段</p>"
        )
    if r.get("stills"):
        note = "双图左为基准、右为当前。" if "revision" in r["checks"] else ""
        parts.append(
            f"<h2>实片抽帧 · Encoded frames</h2><p>{note}检查时间点前后、字幕遮挡、视觉重心及可读状态。</p><section>"
        )
        batch = 0
        for f in r["stills"]:
            if f["batch"] != batch:
                batch = f["batch"]
                parts.append(f"</section><h3>第 {batch} 批</h3><section>")
            kind = "pair" if f["comparison"] else ""
            parts.append(
                f'<figure class="{kind}"><a href="{f["file"]}"><img loading="lazy" src="{f["file"]}" alt="{stamp(f["at"])}"></a><figcaption><b>{stamp(f["at"])}</b>{escape(f["label"])}</figcaption></figure>'
            )
        parts.append("</section>")
    parts.append("<p><small>SHA-256　" + escape(r.get("video_sha256", "—")) + "</small></p></html>")
    (out / "index.html").write_text("\n".join(parts), encoding="utf-8")
