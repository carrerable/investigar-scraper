"""YouTube Data API v3: vídeos por búsqueda y sus comentarios principales. Necesita YOUTUBE_API_KEY en .env.

Cuota: 10 000 unidades/día por proyecto de Google. search = 100; videos.list y commentThreads.list = 1.
El gasto del día se anota en datos/_cuota_youtube.json y la fuente se bloquea al pasar de TOPE_DIA.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path

from reddit_scraper import almacen
from reddit_scraper.reddit import Cliente

NOMBRE = "yt"
BASE = "https://www.googleapis.com/youtube/v3"
COSTE_BUSQUEDA = 100
TOPE_DIA = 8000
MAX_BUSQUEDAS = 2
POR_BUSQUEDA = 15
RUTA_CUOTA = Path("datos") / "_cuota_youtube.json"


def gastado_hoy(ruta=RUTA_CUOTA, hoy: str | None = None) -> int:
    hoy = hoy or date.today().isoformat()
    try:
        d = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    return int(d.get("unidades", 0)) if d.get("fecha") == hoy else 0


def sumar_gasto(unidades: int, ruta=RUTA_CUOTA, hoy: str | None = None) -> None:
    hoy = hoy or date.today().isoformat()
    total = gastado_hoy(ruta, hoy) + unidades
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps({"fecha": hoy, "unidades": total}), encoding="utf-8")


def _get(cliente: Cliente, ruta: str, params: dict, coste: int) -> dict:
    clave = os.environ.get("YOUTUBE_API_KEY")
    if not clave:
        raise RuntimeError("falta YOUTUBE_API_KEY en .env")
    sumar_gasto(coste)  # se anota antes de llamar: si falla, se cuenta de más, no de menos
    try:
        return cliente.get_json(f"{BASE}{ruta}", params, headers={"X-Goog-Api-Key": clave})
    except RuntimeError as e:
        if str(e) == "HTTP 403":
            raise RuntimeError("HTTP 403 (cuota agotada, comentarios desactivados o clave sin permiso)") from e
        raise


def _epoch(texto: str | None) -> int:
    try:
        return int(datetime.fromisoformat((texto or "").replace("Z", "+00:00")).timestamp())
    except ValueError:
        return 0


def buscar_videos(
    cliente: Cliente, consultas: list[str], despues: int | None, por_busqueda: int = POR_BUSQUEDA
) -> list[dict]:
    consultas = consultas[:MAX_BUSQUEDAS]
    if gastado_hoy() + COSTE_BUSQUEDA * len(consultas) > TOPE_DIA:
        raise RuntimeError(f"tope local de cuota de YouTube ({TOPE_DIA} unidades/día)")
    ids: list[str] = []
    for q in consultas:
        params = {"part": "snippet", "q": q, "type": "video", "order": "relevance", "maxResults": por_busqueda}
        if despues is not None:
            params["publishedAfter"] = datetime.fromtimestamp(despues, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        datos = _get(cliente, "/search", params, COSTE_BUSQUEDA)
        for it in datos.get("items") or []:
            vid = (it.get("id") or {}).get("videoId")
            if vid and vid not in ids:
                ids.append(vid)
    if not ids:
        return []
    datos = _get(cliente, "/videos", {"part": "snippet,statistics", "id": ",".join(ids[:50])}, 1)
    candidatos = []
    for v in datos.get("items") or []:
        sn = v.get("snippet") or {}
        st = v.get("statistics") or {}
        candidatos.append(
            {
                "id": v["id"],
                "titulo": sn.get("title") or "",
                "texto": sn.get("description") or "",
                "score": int(st.get("likeCount") or 0),
                "num_comentarios": int(st.get("commentCount") or 0),
                "creado_utc": _epoch(sn.get("publishedAt")),
                "autor": sn.get("channelTitle") or "",
            }
        )
    return candidatos


def descargar_hilo(cliente: Cliente, candidato: dict, min_score: int, max_comentarios: int = 30) -> dict:
    datos = _get(
        cliente,
        "/commentThreads",
        {
            "part": "snippet",
            "videoId": candidato["id"],
            "order": "relevance",
            "maxResults": min(max_comentarios, 50),
            "textFormat": "plainText",
        },
        1,
    )
    comentarios = []
    for it in datos.get("items") or []:
        s = ((it.get("snippet") or {}).get("topLevelComment") or {}).get("snippet") or {}
        texto = s.get("textOriginal") or s.get("textDisplay") or ""
        likes = int(s.get("likeCount") or 0)
        if texto and likes >= min_score:
            comentarios.append(
                {"autor": s.get("authorDisplayName") or "[eliminado]", "score": likes, "profundidad": 0, "texto": texto}
            )
    comentarios.sort(key=lambda c: c["score"], reverse=True)
    return {
        "fuente": NOMBRE,
        "id": candidato["id"],
        "url": f"https://www.youtube.com/watch?v={candidato['id']}",
        "lugar": candidato["autor"] or "YouTube",
        "titulo": candidato["titulo"],
        "autor": candidato["autor"] or "[eliminado]",
        "score": candidato["score"],
        "num_comentarios": candidato["num_comentarios"],
        "creado_utc": candidato["creado_utc"],
        "texto": candidato["texto"],
        "nsfw": False,
        "comentarios": comentarios[:max_comentarios],
    }


def obtener_hilos(
    cliente: Cliente,
    tema: str,
    claves: list[str],
    limite: int,
    despues: int | None,
    min_score: int,
    max_comentarios: int = 30,
) -> list[dict]:
    """Interfaz común de las fuentes. Solo comentarios principales de cada vídeo (sin respuestas ni transcripción)."""
    consultas = claves or [tema]
    terms = almacen.terminos(" ".join(consultas))
    candidatos = almacen.rankear_hilos(buscar_videos(cliente, consultas, despues), terms, limite)
    hilos = []
    for c in candidatos:
        try:
            hilos.append(descargar_hilo(cliente, c, min_score, max_comentarios))
        except Exception:
            continue  # p. ej. comentarios desactivados (403) o vídeo borrado (404)
    return hilos
