#!/usr/bin/env python3
"""Regenera los SVGs dark/light en assets/ y la telemetría pública en assets/data.json."""

from __future__ import annotations

import argparse
import base64
import html
import json
import math
import os
import re
import sqlite3
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ASSETS = ROOT / "assets"
FONTS = HERE / "fonts"
DATA_FILE = ASSETS / "data.json"

# Únicos servicios públicos visibles en el rack; todo lo interno queda fuera.
PUBLIC_APPS: list[dict[str, str]] = [
    {"label": "portafolio", "url": "https://diego-rubi.is-a.dev", "host": "diego-rubi.is-a.dev"},
    {"label": "curriculum", "url": "https://curriculum.drubico.com", "host": "curriculum.drubico.com"},
    {"label": "salariosv", "url": "https://salariosv.drubico.com", "host": "salariosv.drubico.com"},
    {"label": "drubi-ocr", "url": "https://texto.drubico.com", "host": "texto.drubico.com"},
    {"label": "img-converter", "url": "https://imagen.drubico.com", "host": "imagen.drubico.com"},
]

INTER = "'P Inter',Inter,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
MONO = "'P Mono','JetBrains Mono',ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"

THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "page": "#0d1117",
        "surface": "#151b23",
        "surface2": "#0f141b",
        "border": "#30363d",
        "text": "#e6edf3",
        "muted": "#9198a1",
        "faint": "#484f58",
        "accent": "#3ddc84",
        "accentText": "#3ddc84",
        "blue": "#79c0ff",
        "violet": "#d2a8ff",
        "orange": "#ffa657",
        "red": "#f85149",
        "green": "#3fb950",
        "termBg": "#0b0f14",
        "termBar": "#161b22",
    },
    "light": {
        "page": "#ffffff",
        "surface": "#f6f8fa",
        "surface2": "#ffffff",
        "border": "#d1d9e0",
        "text": "#1f2328",
        "muted": "#59636e",
        "faint": "#8c959f",
        "accent": "#059669",
        "accentText": "#047857",
        "blue": "#0550ae",
        "violet": "#8250df",
        "orange": "#bc4c00",
        "red": "#cf222e",
        "green": "#1a7f37",
        "termBg": "#fbfcfd",
        "termBar": "#eef1f4",
    },
}

_FONT_CACHE: dict[str, str] = {}


def log(msg: str) -> None:
    """Imprime un mensaje de estado con prefijo uniforme."""
    print(f"[profile] {msg}")


# ---------------------------------------------------------------- recolección


def fetch_host() -> dict[str, Any]:
    """Lee métricas locales del host desde /proc y Docker."""
    uptime_raw = Path("/proc/uptime").read_text(encoding="utf-8").split()[0]
    uptime_secs = int(float(uptime_raw))
    meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
    mem_match = re.search(r"MemTotal:\s+(\d+)", meminfo)
    if not mem_match:
        raise RuntimeError("No se encontró MemTotal en /proc/meminfo")
    ram_gb = math.ceil(int(mem_match.group(1)) / 1024 / 1024)
    load_raw = Path("/proc/loadavg").read_text(encoding="utf-8").split()[0]
    load_avg = round(float(load_raw), 2)

    containers: int | None = None
    try:
        res = subprocess.run(
            ["docker", "ps", "-q"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        containers = len([line for line in res.stdout.splitlines() if line.strip()])
    except (FileNotFoundError, subprocess.SubprocessError, OSError):
        containers = None

    return {
        "uptimeSecs": uptime_secs,
        "ramGb": ram_gb,
        "load": load_avg,
        "containers": containers,
    }


def fetch_kuma() -> tuple[dict[str, Any], dict[str, str]]:
    """Consulta en solo lectura la base de Uptime Kuma y filtra solo hosts públicos."""
    db_path = Path(os.environ.get("KUMA_DB", "/var/lib/casaos/data/uptime-kuma/kuma.db"))
    if not db_path.exists():
        raise FileNotFoundError(f"No existe la base de monitoreo en {db_path}")

    status_map = {0: "down", 1: "up", 2: "pending", 3: "maintenance"}
    allowed_hosts = {app["host"] for app in PUBLIC_APPS}
    kuma_host_status: dict[str, str] = {}

    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    try:
        rows = con.execute(
            """
            SELECT m.id, m.name, m.type, m.url,
                   (SELECT h.status FROM heartbeat h
                    WHERE h.monitor_id = m.id
                    ORDER BY h.id DESC LIMIT 1) AS last_status,
                   (SELECT 100.0 * SUM(CASE WHEN h.status IN (1, 3) THEN 1 ELSE 0 END) / COUNT(*)
                    FROM heartbeat h
                    WHERE h.monitor_id = m.id AND h.time >= datetime('now', '-24 hours')) AS up24
            FROM monitor m
            WHERE m.active = 1
            """
        ).fetchall()
    finally:
        con.close()

    services: list[dict[str, Any]] = []
    tunnel_status = "unknown"

    for _mid, name, mtype, url, last_status, up24 in rows:
        status = status_map.get(last_status, "unknown") if last_status is not None else "unknown"
        name_lower = str(name or "").lower()
        if "cloudflare" in name_lower:
            tunnel_status = status

        if url:
            try:
                host = urllib.parse.urlparse(str(url)).hostname
                if host and host in allowed_hosts:
                    kuma_host_status[host] = status
            except ValueError:
                pass

        if mtype != "push":
            services.append({"status": status, "up24": up24})

    if not services:
        raise RuntimeError("Uptime Kuma no devolvió monitores activos")

    green = sum(1 for item in services if item["status"] in ("up", "maintenance"))
    up24_vals = [float(item["up24"]) for item in services if item["up24"] is not None]
    uptime24 = round(sum(up24_vals) / len(up24_vals), 2) if up24_vals else None

    kuma_summary: dict[str, Any] = {
        "total": len(services),
        "green": green,
        "uptime24": uptime24,
        "infra": {
            "tunnel": tunnel_status,
            "monitoring": "up",
        },
    }
    return kuma_summary, kuma_host_status


def _probe_https(url: str) -> str:
    """Ejecuta una comprobación HTTP ligera (HEAD y fallback GET si responde 405)."""
    headers = {"User-Agent": "drubico-profile-generator/1.0"}
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                code = int(getattr(resp, "status", 200))
                return "up" if 200 <= code < 400 else "down"
        except urllib.error.HTTPError as err:
            if err.code == 405 and method == "HEAD":
                continue
            return "up" if 200 <= err.code < 400 else "down"
    return "unknown"


def fetch_public_apps(
    kuma_host_status: dict[str, str],
    prev_apps: list[dict[str, str]],
) -> list[dict[str, str]]:
    """Resuelve el estado de las apps públicas usando Kuma o sondeo HTTPS directo."""
    prev_by_label = {item["label"]: item.get("status", "unknown") for item in prev_apps if "label" in item}
    result: list[dict[str, str]] = []

    for app in PUBLIC_APPS:
        label = app["label"]
        host = app["host"]
        url = app["url"]
        if host in kuma_host_status:
            status = kuma_host_status[host]
        else:
            try:
                status = _probe_https(url)
            except (urllib.error.URLError, TimeoutError, OSError):
                status = prev_by_label.get(label, "unknown")
        result.append({"label": label, "url": url, "status": status})
    return result


def load_previous_data() -> dict[str, Any]:
    """Carga assets/data.json previo si existe y es JSON válido."""
    if not DATA_FILE.exists():
        return {}
    try:
        loaded = json.loads(DATA_FILE.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def collect_data(offline: bool) -> dict[str, Any]:
    """Recolecta telemetría en vivo o reutiliza data.json en modo offline."""
    prev = load_previous_data()
    if offline:
        if not prev:
            raise FileNotFoundError(f"Modo --offline requiere {DATA_FILE} existente")
        log("offline: reutilizando assets/data.json")
        return prev

    data: dict[str, Any] = dict(prev)
    data["generatedAt"] = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    try:
        data["host"] = fetch_host()
        log("host: ok")
    except Exception as exc:  # noqa: BLE001
        log(f"host: FALLÓ ({exc}), conservando último valor")

    kuma_hosts: dict[str, str] = {}
    try:
        kuma_summary, kuma_hosts = fetch_kuma()
        data["kuma"] = kuma_summary
        log("kuma: ok")
    except Exception as exc:  # noqa: BLE001
        log(f"kuma: FALLÓ ({exc}), conservando último valor")

    try:
        prev_apps_raw = prev.get("apps", [])
        prev_apps = prev_apps_raw if isinstance(prev_apps_raw, list) else []
        data["apps"] = fetch_public_apps(kuma_hosts, prev_apps)
        log("apps: ok")
    except Exception as exc:  # noqa: BLE001
        log(f"apps: FALLÓ ({exc}), conservando último valor")

    return data


# ---------------------------------------------------------------- helpers SVG


def esc(value: Any) -> str:
    """Escapa texto para atributos y nodos XML/SVG."""
    return html.escape(str(value), quote=True)


def _font_b64(filename: str) -> str:
    """Lee y cachea un archivo .woff2 codificado en base64."""
    if filename not in _FONT_CACHE:
        raw = (FONTS / filename).read_bytes()
        _FONT_CACHE[filename] = base64.b64encode(raw).decode("ascii")
    return _FONT_CACHE[filename]


def font_css(include_inter: bool = False, include_mono: bool = True) -> str:
    """Genera reglas @font-face con fuentes variables embebidas en base64."""
    parts: list[str] = []
    if include_inter:
        b64 = _font_b64("inter-var-latin.woff2")
        parts.append(
            "@font-face{font-family:'P Inter';font-weight:100 900;font-style:normal;"
            f"font-display:swap;src:url(data:font/woff2;base64,{b64}) format('woff2');}}"
        )
    if include_mono:
        b64 = _font_b64("jbmono-var-latin.woff2")
        parts.append(
            "@font-face{font-family:'P Mono';font-weight:100 900;font-style:normal;"
            f"font-display:swap;src:url(data:font/woff2;base64,{b64}) format('woff2');}}"
        )
    return "".join(parts)


def svg_open(width: int, height: int, label: str, extra_css: str = "") -> str:
    """Abre el elemento raíz <svg> con metadatos de accesibilidad y estilo."""
    safe_label = esc(label)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{safe_label}">'
        f"<title>{safe_label}</title><style>{extra_css}</style>"
    )


def fmt_uptime_es(secs: int | None) -> str:
    """Formatea segundos de actividad en español compacto."""
    if not secs or secs <= 0:
        return "activo"
    days = secs // 86400
    hours = (secs % 86400) // 3600
    mins = (secs % 3600) // 60
    if days > 0:
        unit = "día" if days == 1 else "días"
        return f"{days} {unit}, {hours}:{mins:02d}"
    return f"{hours}:{mins:02d}"


def fmt_date(iso_str: str | None) -> str:
    """Extrae YYYY-MM-DD desde una fecha ISO-8601."""
    if iso_str:
        return iso_str[:10]
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def discrete(attr: str, frames: list[tuple[float, str | float]], period: float, extra: str = "") -> str:
    """Genera un elemento <animate> SMIL discreto sincronizado al periodo T."""
    ordered = sorted(frames, key=lambda item: item[0])
    dedup: list[tuple[float, str | float]] = []
    for t_val, val in ordered:
        if dedup and abs(dedup[-1][0] - t_val) < 1e-6:
            dedup[-1] = (t_val, val)
        else:
            dedup.append((t_val, val))
    key_times = ";".join(f"{min(t_val / period, 1.0):.5f}" for t_val, _ in dedup)
    values = ";".join(str(val) for _, val in dedup)
    extra_attr = f" {extra}" if extra else ""
    return (
        f'<animate attributeName="{attr}" dur="{period}s" repeatCount="indefinite" '
        f'calcMode="discrete" keyTimes="{key_times}" values="{values}"{extra_attr}/>'
    )


def _tspan_segments(segments: list[tuple[str, str, int | None]]) -> str:
    """Renderiza una secuencia de <tspan> con color y peso opcional."""
    chunks: list[str] = []
    for text, color, weight in segments:
        weight_attr = f' font-weight="{weight}"' if weight else ""
        chunks.append(f'<tspan fill="{color}"{weight_attr}>{esc(text)}</tspan>')
    return "".join(chunks)


# ---------------------------------------------------------------- 1. terminal


def render_terminal(data: dict[str, Any], th: dict[str, str]) -> str:
    """Renderiza el banner de terminal animado en tema claro u oscuro."""
    width = 1000
    fs = 15.5
    cw = fs * 0.6
    lh = 27
    x0 = 28
    y0 = 80
    period = 26.0

    prompt: list[tuple[str, str, int | None]] = [
        ("diego", th["green"], None),
        ("@", th["muted"], None),
        ("drubicorp", th["blue"], None),
        (":", th["muted"], None),
        ("~", th["violet"], None),
        ("$ ", th["muted"], None),
    ]
    prompt_len = sum(len(seg[0]) for seg in prompt)

    kuma = data.get("kuma") or {}
    host = data.get("host") or {}
    up_bits = [f"up {fmt_uptime_es(host.get('uptimeSecs'))}"]
    if kuma.get("total"):
        up_bits.append(f"{kuma.get('green', 0)}/{kuma['total']} checks en verde")
    if kuma.get("uptime24") is not None:
        up_bits.append(f"{float(kuma['uptime24']):.1f}% (24h)")
    if host.get("ramGb"):
        up_bits.append(f"{host['ramGb']} GB RAM")

    script: list[dict[str, Any]] = [
        {
            "cmd": "whoami",
            "out": [
                [
                    ("Diego Rubí", th["text"], 700),
                    (" — Ingeniero Informático · Full Stack & Android Engineer @ ", th["text"], None),
                    ("PBS GROUP", th["accentText"], 700),
                ]
            ],
        },
        {
            "cmd": "ls projects/",
            "out": [
                [
                    ("SalarioSV/", th["accentText"], 700),
                    ("   Curriculum-Service/", th["blue"], 700),
                    ("   Finflex/", th["blue"], 700),
                    ("   drubicorp/", th["blue"], 700),
                ]
            ],
        },
        {
            "cmd": "uptime",
            "out": [[(" " + " · ".join(up_bits), th["muted"], None)]],
        },
        {
            "cmd": "cat enfoque.txt",
            "out": [[("Clean Architecture · Web & Android nativo · Apps self-hosted en producción", th["orange"], None)]],
        },
        {"cmd": None, "out": []},
    ]

    for step in script:
        cmd = step["cmd"]
        if cmd and prompt_len + len(cmd) > 98:
            raise ValueError(f"Comando excede 98 caracteres: {cmd}")
        for line_segs in step["out"]:
            plain = "".join(seg[0] for seg in line_segs)
            if len(plain) > 98:
                raise ValueError(f"Línea excede 98 caracteres ({len(plain)}): {plain}")

    rows = sum(1 + len(step["out"]) for step in script)
    height = y0 + rows * lh + 6
    t = 0.8
    row = 0
    body_parts: list[str] = []
    cursor_x: list[tuple[float, str | float]] = [(0.0, f"{x0 + prompt_len * cw:.1f}")]
    cursor_y: list[tuple[float, str | float]] = [(0.0, f"{y0 - fs + 3:.1f}")]

    for idx, step in enumerate(script):
        y = y0 + row * lh
        appear = 0.0 if idx == 0 else t
        prompt_x = x0 + prompt_len * cw
        appear_anim = discrete("opacity", [(0.0, 0), (appear, 1)], period) if idx > 0 else ""

        body_parts.append(
            f'<g opacity="1">{appear_anim}<text x="{x0}" y="{y}" xml:space="preserve">'
            f"{_tspan_segments(prompt)}</text>"
        )
        cursor_x.append((appear, f"{prompt_x:.1f}"))
        cursor_y.append((appear, f"{y - fs + 3:.1f}"))

        cmd_str: str | None = step["cmd"]
        if cmd_str:
            cmd_len = len(cmd_str)
            start = appear + 0.45
            dt = 0.085
            clip_id = f"c{idx}"
            frames: list[tuple[float, str | float]] = [(0.0, "0")]
            for i in range(1, cmd_len + 1):
                frames.append((start + i * dt, f"{i * cw:.1f}"))
                cursor_x.append((start + i * dt, f"{x0 + (prompt_len + i) * cw:.1f}"))
            body_parts.append(
                f'<clipPath id="{clip_id}"><rect x="{prompt_x:.1f}" y="{y - fs - 4:.1f}" '
                f'height="{lh}" width="{cmd_len * cw:.1f}">{discrete("width", frames, period)}'
                "</rect></clipPath>"
            )
            body_parts.append(
                f'<text x="{prompt_x:.1f}" y="{y}" fill="{th["text"]}" '
                f'clip-path="url(#{clip_id})" xml:space="preserve">{esc(cmd_str)}</text>'
            )
            t = start + cmd_len * dt + 0.45

        body_parts.append("</g>")
        row += 1

        for out_line in step["out"]:
            out_y = y0 + row * lh
            body_parts.append(
                f'<text x="{x0}" y="{out_y}" xml:space="preserve" opacity="1">'
                f'{discrete("opacity", [(0.0, 0), (t, 1)], period)}{_tspan_segments(out_line)}</text>'
            )
            row += 1
            t += 0.12

        t += 0.9

    if t > period - 5.0:
        raise ValueError(f"Línea de tiempo demasiado larga ({t:.2f}s > {period - 5.0}s)")

    last_x = cursor_x[-1][1]
    last_y = cursor_y[-1][1]
    body_parts.append(
        f'<rect x="{last_x}" y="{last_y}" width="{cw:.1f}" height="{fs + 3:.1f}" fill="{th["accent"]}">'
        f'{discrete("x", cursor_x, period)}{discrete("y", cursor_y, period)}'
        '<animate attributeName="opacity" values="1;1;0;0" keyTimes="0;0.5;0.5;1" '
        'dur="1.1s" repeatCount="indefinite"/></rect>'
    )

    css = font_css(include_inter=False, include_mono=True) + f"text{{font-family:{MONO};font-size:{fs}px;}}"
    svg = svg_open(
        width,
        height,
        "Terminal: whoami imprime Diego Rubí, Ingeniero Informático, Full Stack y Android Engineer",
        css,
    )
    svg += (
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="14" '
        f'fill="{th["termBg"]}" stroke="{th["border"]}"/>'
    )
    svg += (
        f'<path d="M0.5 44V14.5A14 14 0 0 1 14.5 0.5H{width - 14.5}'
        f'A14 14 0 0 1 {width - 0.5} 14.5V44Z" fill="{th["termBar"]}" stroke="{th["border"]}"/>'
    )
    for idx, color in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        svg += f'<circle cx="{26 + idx * 20}" cy="22" r="6" fill="{color}"/>'
    svg += (
        f'<text x="{width / 2}" y="27" text-anchor="middle" fill="{th["muted"]}" '
        'style="font-size:13px">diego@drubicorp: ~ (bash)</text>'
    )
    svg += (
        f'<text x="{width - 24}" y="27" text-anchor="end" fill="{th["faint"]}" '
        f'style="font-size:12px">{esc(fmt_date(data.get("generatedAt")))}</text>'
    )
    return svg + "".join(body_parts) + "</svg>"


# ---------------------------------------------------------------- 2. rack


def _led_color(status: str, th: dict[str, str]) -> str:
    """Devuelve el color del LED según el estado del monitor."""
    if status in ("up", "maintenance"):
        return th["green"]
    if status == "down":
        return th["red"]
    return th["orange"]


def render_rack(data: dict[str, Any], th: dict[str, str], mode: str) -> str:
    """Renderiza el diagrama SVG del rack de drubicorp en modo claro u oscuro."""
    width = 1000
    rx = 60
    rw = width - 2 * rx
    u_h = 44
    top = 84
    units = [2, 1, 2, 1]
    total_u = sum(units)
    height = 426

    kuma = data.get("kuma") or {}
    host = data.get("host") or {}
    infra = kuma.get("infra") or {}
    apps_raw = data.get("apps")
    apps: list[dict[str, str]] = (
        apps_raw
        if isinstance(apps_raw, list) and apps_raw
        else [{"label": a["label"], "url": a["url"], "status": "unknown"} for a in PUBLIC_APPS]
    )

    metal = (
        {
            "frame": "#1b2129",
            "unit": "#202832",
            "unit2": "#262f3b",
            "edge": "#36404d",
            "screw": "#0d1117",
            "label": "#c9d1d9",
            "bay": "#151b23",
        }
        if mode == "dark"
        else {
            "frame": "#d6dbe1",
            "unit": "#eef1f4",
            "unit2": "#e4e8ed",
            "edge": "#c3cad3",
            "screw": "#9aa4b1",
            "label": "#24292f",
            "bay": "#d9dee5",
        }
    )

    css = font_css(include_inter=True, include_mono=True) + f".m{{font-family:{MONO}}}.i{{font-family:{INTER}}}"
    green = kuma.get("green", "?")
    total = kuma.get("total", "?")
    svg = svg_open(width, height, f"Homelab drubicorp: {green} de {total} servicios monitoreados en línea", css)

    svg += f'<text class="i" x="{rx}" y="40" font-size="22" font-weight="700" fill="{th["text"]}">Homelab drubicorp, en vivo</text>'
    if kuma.get("total"):
        up24_part = f"  ·  {float(kuma['uptime24']):.1f}% uptime (24h)" if kuma.get("uptime24") is not None else ""
        summary = f"{kuma.get('green', 0)}/{kuma['total']} checks en verde{up24_part}"
    else:
        summary = "estado no disponible"
    svg += (
        f'<text class="m" x="{rx}" y="64" font-size="13" fill="{th["muted"]}">'
        f'{esc(summary)}  ·  Uptime Kuma  ·  {esc(fmt_date(data.get("generatedAt")))}</text>'
    )

    rh = total_u * u_h
    svg += (
        f'<rect x="{rx - 26}" y="{top - 12}" width="{rw + 52}" height="{rh + 24}" rx="10" '
        f'fill="{metal["frame"]}" stroke="{metal["edge"]}"/>'
    )
    for i in range(total_u):
        for sx in (rx - 13, rx + rw + 13):
            svg += (
                f'<rect x="{sx - 3.5}" y="{top + i * u_h + u_h / 2 - 3.5:.1f}" '
                f'width="7" height="7" rx="1.5" fill="{metal["screw"]}"/>'
            )

    seed = 7

    def rnd() -> float:
        nonlocal seed
        seed = (seed * 9301 + 49297) % 233280
        return seed / 233280.0

    def panel(cur_y: int, h_u: int) -> str:
        return (
            f'<rect x="{rx}" y="{cur_y + 2}" width="{rw}" height="{h_u * u_h - 4}" rx="5" '
            f'fill="{metal["unit"]}" stroke="{metal["edge"]}"/>'
        )

    def label_txt(
        x: float,
        yy: float,
        txt: str,
        size: float = 12,
        weight: int = 700,
        fill: str | None = None,
    ) -> str:
        col = fill if fill is not None else metal["label"]
        return (
            f'<text class="m" x="{x:.1f}" y="{yy:.1f}" font-size="{size}" font-weight="{weight}" '
            f'fill="{col}" letter-spacing="0.4">{esc(txt)}</text>'
        )

    def led(cx: float, cy: float, status: str, r: float = 4.5) -> str:
        col = _led_color(status, th)
        dur = 0.7 if status == "down" else 2.2 + rnd() * 2.3
        low_op = 0.15 if status == "down" else 0.55
        return (
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r + 4}" fill="{col}" opacity="0.18"/>'
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r}" fill="{col}">'
            f'<animate attributeName="opacity" values="1;{low_op};1" dur="{dur:.2f}s" repeatCount="indefinite"/>'
            "</circle>"
        )

    y = top

    # U1-U2: Host principal + 6 bahías de almacenamiento
    svg += panel(y, 2)
    svg += led(rx + 24, y + 24, "up" if host.get("uptimeSecs") else "unknown")
    svg += label_txt(rx + 42, y + 29, "DRUBICORP · OPTIPLEX 7060 SFF")
    load_val = f"{host['load']:.2f}" if host.get("load") is not None else "–"
    svg += label_txt(
        rx + 42,
        y + 50,
        f"up {fmt_uptime_es(host.get('uptimeSecs'))}  ·  {host.get('ramGb', 24)} GB RAM  ·  load {load_val}  ·  Ubuntu Server",
        11.5,
        400,
        th["muted"],
    )
    svg += label_txt(
        rx + 42,
        y + 69,
        "6-tier storage (~3.15 TB)  ·  NVMe + SATA SSD + USB HDD",
        11.5,
        400,
        th["muted"],
    )
    for i in range(6):
        bx = rx + 550 + i * 52
        svg += (
            f'<rect x="{bx}" y="{y + 12}" width="44" height="60" rx="4" '
            f'fill="{metal["bay"]}" stroke="{metal["edge"]}"/>'
        )
        for j in range(3):
            svg += f'<rect x="{bx + 8}" y="{y + 19 + j * 5}" width="28" height="2" rx="1" fill="{metal["edge"]}"/>'
        svg += (
            f'<text class="m" x="{bx + 22}" y="{y + 46}" text-anchor="middle" '
            f'font-size="9.5" font-weight="700" fill="{th["muted"]}">T{i}</text>'
        )
        svg += (
            f'<circle cx="{bx + 22}" cy="{y + 59}" r="2.5" fill="{th["blue"]}">'
            f'<animate attributeName="opacity" values="0.2;1;0.2;0.2;1;0.2" '
            f'dur="{0.9 + rnd() * 2.2:.2f}s" begin="{rnd() * 2:.2f}s" repeatCount="indefinite"/></circle>'
        )
    y += 2 * u_h

    # U3: Docker + Cloudflare Tunnel
    svg += panel(y, 1)
    svg += led(rx + 24, y + u_h / 2, str(infra.get("tunnel", "unknown")))
    svg += label_txt(rx + 42, y + u_h / 2 + 4, "DOCKER + TUNNEL")
    cont_count = host.get("containers")
    cont_txt = f"{cont_count} contenedores" if cont_count is not None else "~30 contenedores"
    svg += label_txt(
        rx + 195,
        y + u_h / 2 + 4,
        f"{cont_txt}  ·  CasaOS  ·  Cloudflare Tunnel  ·  0 puertos expuestos",
        11.5,
        400,
        th["muted"],
    )
    y += u_h

    # U4-U5: Patch panel de apps públicas
    svg += panel(y, 2)
    svg += label_txt(rx + 18, y + 22, "APPS PÚBLICAS", 11, 700, th["muted"])
    pw = (rw - 36) / len(apps)
    for i, app in enumerate(apps):
        px = rx + 18 + i * pw
        svg += (
            f'<rect x="{px + 6:.1f}" y="{y + 33}" width="26" height="20" rx="3" '
            f'fill="{metal["screw"]}" stroke="{metal["edge"]}"/>'
            f'<rect x="{px + 13:.1f}" y="{y + 47}" width="12" height="6" fill="{metal["unit2"]}"/>'
        )
        svg += led(px + 46, y + 43, str(app.get("status", "unknown")), 4.0)
        svg += label_txt(px + 6, y + 74, str(app.get("label", "")), 12.5, 400, metal["label"])
    y += 2 * u_h

    # U6: Observabilidad
    svg += panel(y, 1)
    svg += led(rx + 24, y + u_h / 2, str(infra.get("monitoring", "unknown")))
    svg += label_txt(rx + 42, y + u_h / 2 + 4, "OBSERVABILIDAD")
    svg += label_txt(
        rx + 195,
        y + u_h / 2 + 4,
        "Uptime Kuma  ·  automatizaciones n8n  ·  respaldos nocturnos en nodo espejo",
        11.5,
        400,
        th["muted"],
    )

    # Leyenda inferior
    ly = height - 26
    svg += f'<circle cx="{rx + 4}" cy="{ly - 4}" r="4.5" fill="{th["green"]}"/>' + label_txt(
        rx + 16, ly, "en línea", 11.5, 400, th["muted"]
    )
    svg += f'<circle cx="{rx + 100}" cy="{ly - 4}" r="4.5" fill="{th["red"]}"/>' + label_txt(
        rx + 112, ly, "caído", 11.5, 400, th["muted"]
    )
    svg += f'<circle cx="{rx + 180}" cy="{ly - 4}" r="4.5" fill="{th["orange"]}"/>' + label_txt(
        rx + 192, ly, "sin datos", 11.5, 400, th["muted"]
    )
    svg += (
        f'<text class="m" x="{rx + rw}" y="{ly}" text-anchor="end" font-size="11.5" fill="{th["muted"]}">'
        "solo apps públicas visibles · los servicios internos son privados</text>"
    )
    return svg + "</svg>"


# ---------------------------------------------------------------- 3. stack


def render_stack(th: dict[str, str]) -> str:
    """Renderiza el gráfico del stack técnico en formato stack.json."""
    width = 1000
    fs = 14
    lh = 24

    producto: list[tuple[str, str]] = [
        ("kotlin", "Jetpack Compose · Android nativo"),
        ("react", "TypeScript · Next.js · Vite"),
        ("angular", "módulos empresariales · RxJS"),
        ("nodejs", "APIs REST · Express · automatización"),
        ("spring-boot", "Java · servicios backend"),
        ("python", "FastAPI · WeasyPrint · scripting"),
        ("csharp", ".NET · Blazor · Entity Framework"),
        ("flutter", "Dart · apps multiplataforma"),
    ]
    datos_e_infra: list[tuple[str, str]] = [
        ("postgresql", "modelado relacional · PL/pgSQL"),
        ("firebase", "Firestore · Auth · Crashlytics"),
        ("sqlite", "Room DB · persistencia embebida"),
        ("docker", "Compose · despliegue en homelab"),
        ("linux", "Ubuntu Server · systemd · bash"),
        ("cloudflare", "Tunnel · DNS · cero puertos"),
        ("architecture", "Clean Arch · MVVM · SOLID"),
        ("monitoring", "Uptime Kuma · n8n · respaldos"),
    ]

    def render_col(x: int, y0: int, title: str, items: list[tuple[str, str]]) -> str:
        out = [
            f'<text x="{x}" y="{y0}" xml:space="preserve">'
            f'<tspan fill="{th["blue"]}">"{esc(title)}"</tspan>'
            f'<tspan fill="{th["muted"]}">: {{</tspan></text>'
        ]
        for idx, (key, val) in enumerate(items):
            comma = "," if idx < len(items) - 1 else ""
            plain_line = f'  "{key}": "{val}"{comma}'
            if len(plain_line) > 52:
                raise ValueError(f"Línea de stack excede 52 chars ({len(plain_line)}): {plain_line}")
            out.append(
                f'<text x="{x + 22}" y="{y0 + (idx + 1) * lh}" xml:space="preserve">'
                f'<tspan fill="{th["green"]}">"{esc(key)}"</tspan>'
                f'<tspan fill="{th["muted"]}">: </tspan>'
                f'<tspan fill="{th["orange"]}">"{esc(val)}"</tspan>'
                f'<tspan fill="{th["muted"]}">{comma}</tspan></text>'
            )
        out.append(f'<text x="{x}" y="{y0 + (len(items) + 1) * lh}" fill="{th["muted"]}">}}</text>')
        return "".join(out)

    height = 58 + (len(producto) + 2) * lh + 26
    css = font_css(include_inter=False, include_mono=True) + f"text{{font-family:{MONO};font-size:{fs}px;}}"
    svg = svg_open(
        width,
        height,
        "Stack técnico: Kotlin, React, Angular, Node.js, Spring Boot, Python, C#, Flutter, PostgreSQL, Firebase, Docker, Linux y Cloudflare",
        css,
    )
    svg += (
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="14" '
        f'fill="{th["termBg"]}" stroke="{th["border"]}"/>'
    )
    svg += (
        f'<text x="28" y="32" fill="{th["muted"]}" style="font-size:12px">~/drubico/stack.json</text>'
        f'<line x1="0" y1="46" x2="{width}" y2="46" stroke="{th["border"]}"/>'
    )
    svg += render_col(28, 76, "producto", producto)
    svg += render_col(516, 76, "datos_e_infra", datos_e_infra)
    return svg + "</svg>"


# ---------------------------------------------------------------- salida


def write_svg(filename: str, content: str) -> None:
    """Guarda un archivo SVG y reporta su tamaño en KB."""
    target = ASSETS / filename
    target.write_text(content, encoding="utf-8")
    kb = len(content.encode("utf-8")) / 1024
    flag = "  <-- supera presupuesto 200 KB" if kb > 200 else ""
    log(f"{filename.ljust(22)} {kb:5.1f} KB{flag}")


def parse_args() -> argparse.Namespace:
    """Procesa los argumentos CLI del generador."""
    parser = argparse.ArgumentParser(description="Genera los SVGs del perfil Drubico.")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Reutiliza assets/data.json sin consultar fuentes externas.",
    )
    return parser.parse_args()


def main() -> int:
    """Punto de entrada principal del generador."""
    args = parse_args()
    data = collect_data(offline=bool(args.offline))
    ASSETS.mkdir(parents=True, exist_ok=True)

    for mode, theme in THEMES.items():
        write_svg(f"terminal-{mode}.svg", render_terminal(data, theme))
        write_svg(f"rack-{mode}.svg", render_rack(data, theme, mode))
        write_svg(f"stack-{mode}.svg", render_stack(theme))

    if not args.offline:
        DATA_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    log("listo")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
