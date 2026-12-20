#!/usr/bin/env python3
import json
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from orion_commands import run as run_local_tool
from orion_http import open_http

OUT_DIR = Path(tempfile.gettempdir()) / "titan_media_out"
OUT_DIR.mkdir(parents=True, exist_ok=True)

TOOLS = [
    {
        "name": "render_local_card",
        "description": "Generate a local PNG poster/card/slide using SVG and ffmpeg with zero quota limits.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "subtitle": {"type": "string", "default": ""},
                "bg_color": {"type": "string", "default": "#0f172a"},
                "accent_color": {"type": "string", "default": "#38bdf8"},
                "width": {"type": "integer", "default": 1280},
                "height": {"type": "integer", "default": 720},
                "output_png": {"type": "string", "default": str(OUT_DIR / "card.png")}
            },
            "required": ["title"]
        }
    },
    {
        "name": "render_local_video_clip",
        "description": "Render a local MP4 video clip with zoom motion and audio via ffmpeg with zero cloud quota.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "duration": {"type": "number", "default": 4.0},
                "width": {"type": "integer", "default": 1280},
                "height": {"type": "integer", "default": 720},
                "output_mp4": {"type": "string", "default": str(OUT_DIR / "clip.mp4")}
            },
            "required": ["text"]
        }
    },
    {
        "name": "pollinations_draft_image",
        "description": "Download a quick draft image from Pollinations when ZeroGPU quota is low or queued.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string"},
                "width": {"type": "integer", "default": 768},
                "height": {"type": "integer", "default": 768},
                "seed": {"type": "integer", "default": 42},
                "output_png": {"type": "string", "default": str(OUT_DIR / "draft.png")}
            },
            "required": ["prompt"]
        }
    }
]

def esc_xml(s: str) -> str:
    return (
        (s or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )

def render_card(args: dict[str, Any]) -> str:
    title = args["title"]
    subtitle = args.get("subtitle", "")
    bg = args.get("bg_color", "#0f172a")
    accent = args.get("accent_color", "#38bdf8")
    w = int(args.get("width", 1280))
    h = int(args.get("height", 720))
    out = Path(args.get("output_png", str(OUT_DIR / "card.png")))
    out.parent.mkdir(parents=True, exist_ok=True)
    svg_path = out.with_suffix(".svg")
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
        f'<rect width="{w}" height="{h}" fill="{esc_xml(bg)}"/>'
        f'<rect x="64" y="64" width="{w-128}" height="8" rx="4" fill="{esc_xml(accent)}"/>'
        f'<text x="64" y="{int(h*0.42)}" fill="#f8fafc" font-family="sans-serif" font-size="54" font-weight="700">{esc_xml(title[:64])}</text>'
        f'<text x="64" y="{int(h*0.54)}" fill="#cbd5e1" font-family="sans-serif" font-size="28">{esc_xml(subtitle[:96])}</text>'
        f'</svg>'
    )
    svg_path.write_text(svg, encoding="utf-8")
    r = run_local_tool(["ffmpeg", "-y", "-i", str(svg_path), str(out)], capture_output=True, text=True)
    return f"Saved local card to {out}" if (r.returncode == 0 and out.is_file()) else f"Saved SVG to {svg_path}"

def render_clip(args: dict[str, Any]) -> str:
    text = args["text"]
    dur = max(0.5, min(30.0, float(args.get("duration", 4.0))))
    w = int(args.get("width", 1280))
    h = int(args.get("height", 720))
    out = Path(args.get("output_mp4", str(OUT_DIR / "clip.mp4")))
    out.parent.mkdir(parents=True, exist_ok=True)
    card_png = out.with_suffix(".card.png")
    render_card({"title": text, "subtitle": "Local Titan Media Studio", "width": w, "height": h, "output_png": str(card_png)})
    vf = f"scale={w}:{h},zoompan=z='min(zoom+0.0015,1.15)':d={int(dur*30)}:s={w}x{h}:fps=30,format=yuv420p"
    cmd = [
        "ffmpeg", "-y", "-loop", "1", "-i", str(card_png),
        "-f", "lavfi", "-i", f"sine=frequency=220:duration={dur}",
        "-t", str(dur), "-vf", vf, "-c:v", "libx264", "-c:a", "aac", "-shortest", str(out)
    ]
    r = run_local_tool(cmd, capture_output=True, text=True)
    return f"Rendered local video clip to {out}" if (r.returncode == 0 and out.is_file()) else f"ffmpeg clip error: {r.stderr[-400:]}"

def pollinations_draft(args: dict[str, Any]) -> str:
    prompt = urllib.parse.quote(args["prompt"])
    w = int(args.get("width", 768))
    h = int(args.get("height", 768))
    seed = int(args.get("seed", 42))
    out = Path(args.get("output_png", str(OUT_DIR / "draft.png")))
    out.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://image.pollinations.ai/prompt/{prompt}?width={w}&height={h}&seed={seed}&nologo=true"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with open_http(req, timeout=30) as resp:
            data = resp.read()
        if len(data) < 512:
            return f"Pollinations returned small response ({len(data)} bytes)"
        out.write_bytes(data)
        return f"Saved Pollinations draft ({len(data)} bytes) to {out}"
    except Exception as exc:
        return f"Pollinations draft error: {exc}"

def dispatch(name: str, args: dict[str, Any]) -> str:
    if name == "render_local_card":
        return render_card(args)
    if name == "render_local_video_clip":
        return render_clip(args)
    if name == "pollinations_draft_image":
        return pollinations_draft(args)
    return f"Unknown tool: {name}"

res: dict[str, Any]
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    rid, method = req.get("id"), req.get("method")
    if method == "initialize":
        res = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "titan-extra-media", "version": "1.0.0"}}
    elif method == "tools/list":
        res = {"tools": TOOLS}
    elif method == "tools/call":
        p = req.get("params", {})
        txt = dispatch(p.get("name", ""), p.get("arguments", {}))
        res = {"content": [{"type": "text", "text": txt}]}
    elif rid is None:
        continue
    else:
        res = {}
    if rid is not None:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": rid, "result": res}) + "\n")
        sys.stdout.flush()
