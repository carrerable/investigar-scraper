"""Cliente de los endpoints públicos .json de Reddit (solo lectura, sin credenciales)."""

from __future__ import annotations

import os
import re
import time
from typing import Any

import requests
from dotenv import load_dotenv

BASE = "https://www.reddit.com"
ARCTIC = "https://arctic-shift.photon-reddit.com"
PULLPUSH = "https://api.pullpush.io/reddit/search/submission/"
UA_POR_DEFECTO = "investigar-scraper/0.1 (+https://github.com/carrerable/investigar-scraper)"
PAUSA_MIN = 1.5
ESPERA_REINTENTO = 10
CODIGOS_REINTENTO = (429, 422)  # 422: Arctic Shift «Timeout. Maybe slow down»
MAX_REINTENTOS = 2
DESDE_VALIDOS = ("hour", "day", "week", "month", "year", "all")


class Cliente:
    def __init__(self, user_agent: str | None = None, dormir=time.sleep, reloj=time.monotonic, sesion=None):
        if user_agent is None:
            load_dotenv()
            user_agent = os.environ.get("REDDIT_USER_AGENT") or UA_POR_DEFECTO
        self.sesion = sesion if sesion is not None else requests.Session()
        self.sesion.headers.update({"User-Agent": user_agent})
        self.dormir = dormir
        self.reloj = reloj
        self._ultima: float | None = None

    def _esperar_ritmo(self) -> None:
        if self._ultima is not None:
            falta = PAUSA_MIN - (self.reloj() - self._ultima)
            if falta > 0:
                self.dormir(falta)

    def get_json(self, url: str, params: dict | None = None, headers: dict | None = None) -> Any:
        reintentos = 0
        while True:
            self._esperar_ritmo()
            resp = self.sesion.get(url, params=params, timeout=20, **({"headers": headers} if headers else {}))
            self._ultima = self.reloj()
            if resp.status_code in CODIGOS_REINTENTO and reintentos < MAX_REINTENTOS:
                reintentos += 1
                self.dormir(ESPERA_REINTENTO)
                continue
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}")
            return resp.json()


def buscar(cliente: Cliente, tema: str, limite: int, desde: str = "all") -> list[str]:
    # `desde` se conserva por compatibilidad: PullPush no lo usa.
    try:
        datos = cliente.get_json(PULLPUSH, {"q": tema, "size": limite})
        return [BASE + h["permalink"] for h in datos.get("data", []) if h.get("permalink")]
    except Exception:
        return []


CAMPOS_BUSQUEDA = "id,title,selftext,score,num_comments,created_utc,subreddit,over_18"


def buscar_en_subs(
    cliente: Cliente, subs: list[str], claves: list[str], despues: int | None, por_consulta: int = 100
) -> list[dict]:
    vistos: set[str] = set()
    posts: list[dict] = []
    for sub in subs:
        for clave in claves:
            params = {
                "subreddit": sub,
                "query": clave,
                "limit": por_consulta,
                "sort": "desc",
                "fields": CAMPOS_BUSQUEDA,
            }
            if despues is not None:
                params["after"] = despues
            try:
                datos = cliente.get_json(f"{ARCTIC}/api/posts/search", params)
            except Exception:
                continue
            for p in datos.get("data") or []:
                if p.get("id") and p["id"] not in vistos:
                    vistos.add(p["id"])
                    posts.append(p)
    return posts


_RE_COMMENTS = re.compile(r"/comments/([a-z0-9]+)", re.I)
_RE_REDDIT_IT = re.compile(r"^https?://redd\.it/([a-z0-9]+)", re.I)


def id_de_url(url: str) -> str | None:
    m = _RE_COMMENTS.search(url)
    if m:
        return m.group(1).lower()
    m = _RE_REDDIT_IT.match(url.strip())
    if m:
        return m.group(1).lower()
    return None


def _autor(valor: Any) -> str:
    if not valor or valor == "[deleted]":
        return "[eliminado]"
    return valor


def _recorrer(hijos: list, salida: list) -> None:
    for hijo in hijos:
        if hijo.get("kind") != "t1":
            continue
        d = hijo.get("data", {})
        salida.append(
            {
                "autor": _autor(d.get("author")),
                "score": d.get("score", 0),
                "profundidad": d.get("depth", 0),
                "texto": d.get("body", ""),
            }
        )
        respuestas = d.get("replies")
        if isinstance(respuestas, dict):
            _recorrer(respuestas.get("data", {}).get("children", []), salida)


def parsear_hilo(post: dict, comentarios: list, min_score: int, max_comentarios: int = 30) -> dict:
    todos: list[dict] = []
    _recorrer(comentarios, todos)
    buenos = [c for c in todos if c["score"] >= min_score]
    buenos.sort(key=lambda c: c["score"], reverse=True)
    return {
        "fuente": "reddit",
        "id": post.get("id"),
        "url": BASE + post.get("permalink", ""),
        "subreddit": post.get("subreddit"),
        "titulo": post.get("title", ""),
        "autor": _autor(post.get("author")),
        "score": post.get("score", 0),
        "num_comentarios": post.get("num_comments", 0),
        "creado_utc": post.get("created_utc", 0),
        "texto": post.get("selftext", ""),
        "nsfw": bool(post.get("over_18")),
        "comentarios": buenos[:max_comentarios],
    }


def descargar_hilo(cliente: Cliente, url: str, min_score: int) -> dict:
    id_ = id_de_url(url)
    if id_ is None:
        raise RuntimeError("no es un hilo")
    posts = cliente.get_json(f"{ARCTIC}/api/posts/ids", {"ids": id_}).get("data") or []
    if not posts:
        raise RuntimeError("sin post")
    arbol = cliente.get_json(f"{ARCTIC}/api/comments/tree", {"link_id": id_, "limit": 200}).get("data") or []
    return parsear_hilo(posts[0], arbol, min_score)
