"""Hacker News vía la API de búsqueda de Algolia (sin clave, solo lectura)."""

from __future__ import annotations

from reddit_scraper import almacen
from reddit_scraper.reddit import Cliente

NOMBRE = "hn"
BASE = "https://hn.algolia.com/api/v1"
POR_CONSULTA = 30


def buscar_historias(
    cliente: Cliente, consultas: list[str], despues: int | None, por_consulta: int = POR_CONSULTA
) -> list[dict]:
    """Historias con más de 1 comentario que coinciden con alguna consulta, sin repetir."""
    vistos: set[str] = set()
    candidatos: list[dict] = []
    ultimo_error: Exception | None = None
    filtros = "num_comments>1" + (f",created_at_i>{despues}" if despues is not None else "")
    for q in consultas:
        params = {"query": q, "tags": "story", "hitsPerPage": por_consulta, "numericFilters": filtros}
        try:
            datos = cliente.get_json(f"{BASE}/search", params)
        except Exception as e:
            ultimo_error = e
            continue
        for h in datos.get("hits") or []:
            id_ = str(h.get("objectID") or "")
            if not id_ or id_ in vistos:
                continue
            vistos.add(id_)
            candidatos.append(
                {
                    "id": id_,
                    "titulo": h.get("title") or "",
                    "texto": almacen.html_a_texto(h.get("story_text") or ""),
                    "score": h.get("points") or 0,
                    "num_comentarios": h.get("num_comments") or 0,
                    "creado_utc": h.get("created_at_i") or 0,
                    "autor": h.get("author") or "[eliminado]",
                }
            )
    if not candidatos and ultimo_error is not None:
        raise ultimo_error
    return candidatos


def _recorrer(hijos: list, profundidad: int, salida: list[dict]) -> None:
    for c in hijos:
        texto = almacen.html_a_texto(c.get("text") or "")
        if c.get("type") == "comment" and texto:
            salida.append(
                {"autor": c.get("author") or "[eliminado]", "score": None, "profundidad": profundidad, "texto": texto}
            )
        _recorrer(c.get("children") or [], profundidad + 1, salida)


def descargar_hilo(cliente: Cliente, candidato: dict, max_comentarios: int = 30) -> dict:
    arbol = cliente.get_json(f"{BASE}/items/{candidato['id']}")
    todos: list[dict] = []
    _recorrer(arbol.get("children") or [], 0, todos)
    todos.sort(key=lambda c: c["profundidad"])  # estable: primero el nivel 0 en el orden de HN
    return {
        "fuente": NOMBRE,
        "id": candidato["id"],
        "url": f"https://news.ycombinator.com/item?id={candidato['id']}",
        "lugar": "HN",
        "titulo": candidato["titulo"],
        "autor": candidato["autor"],
        "score": candidato["score"],
        "num_comentarios": candidato["num_comentarios"],
        "creado_utc": candidato["creado_utc"],
        "texto": candidato["texto"],
        "nsfw": False,
        "comentarios": todos[:max_comentarios],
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
    """Interfaz común de las fuentes. `min_score` no aplica: Algolia no da puntos de comentarios."""
    consultas = claves or [tema]
    terms = almacen.terminos(" ".join(consultas))
    candidatos = almacen.rankear_hilos(buscar_historias(cliente, consultas, despues), terms, limite)
    hilos = []
    for c in candidatos:
        try:
            hilos.append(descargar_hilo(cliente, c, max_comentarios))
        except Exception:
            continue
    return hilos
