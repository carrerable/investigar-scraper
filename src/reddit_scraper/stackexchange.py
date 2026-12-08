"""Stack Exchange vía API 2.3 (sin clave: 300 peticiones/día por IP; con STACKEXCHANGE_KEY, 10 000)."""

from __future__ import annotations

import os
import re
from html import unescape

from reddit_scraper import almacen
from reddit_scraper.reddit import Cliente

NOMBRE = "se"
BASE = "https://api.stackexchange.com/2.3"
SITIO_POR_DEFECTO = "stackoverflow"
MAX_SITIOS = 3
POR_CONSULTA = 30
_RE_SITIO = re.compile(r"^[a-z0-9.]+$")


def parsear_sitios(texto: str | None) -> list[str]:
    """«dba, superuser» → ['dba', 'superuser']; vacío → ['stackoverflow']; máximo 3; ValueError si hay un nombre raro."""
    sitios = [s.strip().lower() for s in (texto or "").split(",") if s.strip()]
    if not sitios:
        return [SITIO_POR_DEFECTO]
    malos = [s for s in sitios if not _RE_SITIO.match(s)]
    if malos:
        raise ValueError(f"sitios no válidos: {', '.join(malos)}")
    return list(dict.fromkeys(sitios))[:MAX_SITIOS]


def _get(cliente: Cliente, ruta: str, params: dict) -> dict:
    clave = os.environ.get("STACKEXCHANGE_KEY")
    if clave:
        params = {**params, "key": clave}
    datos = cliente.get_json(f"{BASE}{ruta}", params)
    espera = datos.get("backoff") if isinstance(datos, dict) else None
    if espera:
        cliente.dormir(min(int(espera), 30))  # la API pide esperar «backoff» segundos
    return datos


def buscar_preguntas(
    cliente: Cliente, sitios: list[str], consultas: list[str], despues: int | None, por_consulta: int = POR_CONSULTA
) -> list[dict]:
    vistos: set[tuple[str, int]] = set()
    candidatos: list[dict] = []
    ultimo_error: Exception | None = None
    for sitio in sitios:
        for q in consultas:
            params = {
                "q": q,
                "site": sitio,
                "sort": "relevance",
                "order": "desc",
                "pagesize": por_consulta,
                "filter": "withbody",
                "answers": 1,
            }
            if despues is not None:
                params["fromdate"] = despues
            try:
                datos = _get(cliente, "/search/advanced", params)
            except Exception as e:
                ultimo_error = e
                continue
            for it in datos.get("items") or []:
                qid = it.get("question_id")
                if qid is None or (sitio, qid) in vistos:
                    continue
                vistos.add((sitio, qid))
                candidatos.append(
                    {
                        "id": str(qid),
                        "sitio": sitio,
                        "url": it.get("link") or "",
                        "titulo": unescape(it.get("title") or ""),
                        "texto": almacen.html_a_texto(it.get("body") or ""),
                        "score": it.get("score") or 0,
                        "num_comentarios": it.get("answer_count") or 0,
                        "creado_utc": it.get("creation_date") or 0,
                        "autor": (it.get("owner") or {}).get("display_name") or "[eliminado]",
                    }
                )
    if not candidatos and ultimo_error is not None:
        raise ultimo_error
    return candidatos


def descargar_respuestas(cliente: Cliente, sitio: str, ids: list[str], min_score: int) -> dict[str, list[dict]]:
    """Una sola petición para todas las preguntas del sitio. Se quedan las respuestas con score >= min_score o aceptadas."""
    datos = _get(
        cliente,
        f"/questions/{';'.join(ids)}/answers",
        {"site": sitio, "sort": "votes", "order": "desc", "pagesize": 100, "filter": "withbody"},
    )
    por_pregunta: dict[str, list[dict]] = {}
    for a in datos.get("items") or []:
        aceptada = bool(a.get("is_accepted"))
        score = a.get("score") or 0
        if score < min_score and not aceptada:
            continue
        texto = almacen.html_a_texto(a.get("body") or "")
        if not texto:
            continue
        por_pregunta.setdefault(str(a.get("question_id")), []).append(
            {
                "autor": (a.get("owner") or {}).get("display_name") or "[eliminado]",
                "score": score,
                "profundidad": 0,
                "texto": ("[aceptada] " if aceptada else "") + texto,
            }
        )
    return por_pregunta


def obtener_hilos(
    cliente: Cliente,
    tema: str,
    claves: list[str],
    limite: int,
    despues: int | None,
    min_score: int,
    max_comentarios: int = 30,
    sitios: list[str] | None = None,
) -> list[dict]:
    """Interfaz común de las fuentes. Cada hilo es una pregunta y sus «comentarios» son sus respuestas."""
    consultas = claves or [tema]
    terms = almacen.terminos(" ".join(consultas))
    sitios = sitios or [SITIO_POR_DEFECTO]
    elegidos = almacen.rankear_hilos(
        buscar_preguntas(cliente, sitios, consultas, despues), terms, limite, min_comentarios=1
    )
    hilos = []
    for sitio in sitios:
        del_sitio = [c for c in elegidos if c["sitio"] == sitio]
        if not del_sitio:
            continue
        try:
            respuestas = descargar_respuestas(cliente, sitio, [c["id"] for c in del_sitio], min_score)
        except Exception:
            continue
        for c in del_sitio:
            coms = respuestas.get(c["id"], [])
            if not coms:
                continue
            hilos.append(
                {
                    "fuente": NOMBRE,
                    "id": c["id"],
                    "url": c["url"],
                    "lugar": sitio,
                    "titulo": c["titulo"],
                    "autor": c["autor"],
                    "score": c["score"],
                    "num_comentarios": c["num_comentarios"],
                    "creado_utc": c["creado_utc"],
                    "texto": c["texto"],
                    "nsfw": False,
                    "comentarios": coms[:max_comentarios],
                }
            )
    return hilos
