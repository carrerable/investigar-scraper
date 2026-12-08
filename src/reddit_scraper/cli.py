"""Línea de comandos: investiga en Reddit, Hacker News, Stack Exchange y YouTube y genera un extracto compacto."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
from collections import Counter
from datetime import datetime
from pathlib import Path

import requests

from reddit_scraper import almacen, hackernews, reddit, stackexchange, youtube

MODOS = {
    "rapido": {"hilos": 6, "comentarios": 5, "max_chars": 8000},
    "normal": {"hilos": 10, "comentarios": 8, "max_chars": 16000},
    "profundo": {"hilos": 20, "comentarios": 15, "max_chars": 32000},
}
CACHE_SEGUNDOS = 7 * 24 * 3600
# Fuentes distintas de Reddit: nombre corto -> módulo con
# `obtener_hilos(cliente, tema, claves, limite, despues, min_score, **opciones) -> list[dict]`.
# Los pasos de Hacker News, Stack Exchange y YouTube añaden aquí su entrada.
FUENTES_EXTRA: dict = {"hn": hackernews, "se": stackexchange, "yt": youtube}


def _leer_urls(ruta: str) -> list[str]:
    urls = []
    for linea in Path(ruta).read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if linea and not linea.startswith("#"):
            urls.append(linea)
    return urls


DIAS_DESDE = {"hour": 1, "day": 1, "week": 7, "month": 30, "year": 365}


def despues_de(desde: str, ahora: float | None = None) -> int | None:
    """Epoch (segundos) a partir del cual buscar; None para `all`."""
    if desde == "all":
        return None
    ahora = time.time() if ahora is None else ahora
    return int(ahora - DIAS_DESDE[desde] * 86400)


def todas_las_fuentes() -> tuple[str, ...]:
    return ("reddit",) + tuple(FUENTES_EXTRA)


def elegir_fuentes(texto: str | None) -> list[str]:
    """«todas» o lista separada por comas → fuentes en el orden de `todas_las_fuentes()`."""
    texto = (texto or "todas").strip().lower()
    todas = todas_las_fuentes()
    if texto == "todas":
        return list(todas)
    pedidas = [f.strip() for f in texto.split(",") if f.strip()]
    malas = [f for f in pedidas if f not in todas]
    if malas or not pedidas:
        raise ValueError(f"fuentes no válidas: {', '.join(malas) or texto}. Opciones: todas, {', '.join(todas)}")
    return [f for f in todas if f in pedidas]


def limite_por_fuente(hilos_modo: int, k: int) -> int:
    """Cuántos hilos baja cada fuente no-Reddit: reparte 1,5 × los hilos del modo, mínimo 3."""
    return max(3, math.ceil(1.5 * hilos_modo / max(k, 1)))


def _opciones_fuente(nombre: str, args) -> dict:
    if nombre == "se":
        return {"sitios": stackexchange.parsear_sitios(args.sitios)}
    return {}


def _fuentes_consultadas(meta: Path) -> set[str]:
    try:
        return set(json.loads(meta.read_text(encoding="utf-8")).get("fuentes", []))
    except (OSError, ValueError):
        return {"reddit"}  # caché anterior a la Fase 2: solo tenía Reddit


def construir_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="reddit_scraper",
        description="Investigador multi-fuente (Reddit vía Arctic Shift y PullPush, Hacker News, Stack Exchange, YouTube).",
    )
    p.add_argument("--tema", help="tema a buscar")
    p.add_argument("--urls", help="archivo .txt con una URL de Reddit por línea")
    p.add_argument("--subs", help="subreddits separados por comas, sin r/")
    p.add_argument("--claves", help="consultas separadas por |; si falta se usa --tema")
    p.add_argument(
        "--fuentes",
        default="todas",
        help="fuentes separadas por comas (reddit, hn, se, yt) o «todas» (por defecto): todas las disponibles",
    )
    p.add_argument(
        "--sitios",
        default=stackexchange.SITIO_POR_DEFECTO,
        help="sitios de Stack Exchange separados por comas (valor api_site_parameter, máximo 3); por defecto stackoverflow",
    )
    p.add_argument("--modo", choices=list(MODOS), default="normal")
    p.add_argument("--min-score", type=int, default=2, dest="min_score")
    p.add_argument("--desde", choices=list(reddit.DESDE_VALIDOS), default="year")
    p.add_argument("--forzar", action="store_true")
    return p


def _hilos_reddit(args, cliente, modo: dict, subs: list[str], claves: list[str], motivos: Counter) -> list[dict]:
    n = math.ceil(1.5 * modo["hilos"])
    urls = _leer_urls(args.urls) if args.urls else []
    if subs:
        posts = reddit.buscar_en_subs(cliente, subs, claves or [args.tema or ""], despues_de(args.desde))
        terms = almacen.terminos(" ".join(claves) if claves else (args.tema or ""))
        urls += almacen.rankear_candidatos(posts, terms, n)
    elif args.tema:
        urls += reddit.buscar(cliente, args.tema, modo["hilos"], args.desde)
    urls = almacen.deduplicar(urls)[:n]
    hilos = []
    for u in urls:
        try:
            hilos.append(reddit.descargar_hilo(cliente, u, args.min_score))
        except Exception as e:
            motivos[motivo_de(e)] += 1
    return hilos


def motivo_de(e: Exception) -> str:
    """Motivo corto y sin URLs: las excepciones de requests pueden llevar la URL (y claves en su query)."""
    if isinstance(e, requests.RequestException):
        codigo = getattr(getattr(e, "response", None), "status_code", None)
        return f"{type(e).__name__} {codigo}" if codigo else type(e).__name__
    texto = re.sub(r"\?[^\s]*", "", str(e))
    return texto or type(e).__name__


def main(argv=None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = construir_parser()
    args = p.parse_args(argv)
    if not args.tema and not args.urls:
        p.error("hay que indicar --tema y/o --urls")
    try:
        fuentes = elegir_fuentes(args.fuentes)
        opciones = {f: _opciones_fuente(f, args) for f in fuentes if f != "reddit"}
    except ValueError as e:
        p.error(str(e))

    modo = MODOS[args.modo]
    subs = [s.strip().removeprefix("r/") for s in (args.subs or "").split(",") if s.strip()]
    claves = [c.strip() for c in (args.claves or "").split("|") if c.strip()]
    nombre = almacen.slug(args.tema) if args.tema else "urls-" + datetime.now().strftime("%Y%m%d-%H%M")
    carpeta = Path("datos") / nombre
    jsonl = carpeta / "hilos.jsonl"
    meta = carpeta / "meta.json"
    extracto = carpeta / "extracto.md"
    tema = args.tema or nombre

    motivos: Counter = Counter()
    previos: list[dict] = []
    hechas: set[str] = set()
    if jsonl.exists() and not args.forzar and time.time() - jsonl.stat().st_mtime < CACHE_SEGUNDOS:
        previos = almacen.leer_jsonl(jsonl)
        hechas = _fuentes_consultadas(meta)
    # Las fuentes no-Reddit necesitan --tema; con solo --urls se saltan.
    pendientes = [f for f in fuentes if f not in hechas and (f == "reddit" or args.tema)]
    cache = not pendientes
    nuevos: list[dict] = []
    consultadas: set[str] = set()
    if pendientes:
        cliente = reddit.Cliente()
        for f in pendientes:
            if f == "reddit":
                nuevos += _hilos_reddit(args, cliente, modo, subs, claves, motivos)
                consultadas.add("reddit")
                continue
            try:
                nuevos += FUENTES_EXTRA[f].obtener_hilos(
                    cliente,
                    args.tema,
                    claves or [args.tema],
                    limite_por_fuente(modo["hilos"], len(fuentes)),
                    despues_de(args.desde),
                    args.min_score,
                    **opciones[f],
                )
                consultadas.add(f)
            except Exception as e:
                motivos[f"{f}: {motivo_de(e)}"] += 1
    todos = previos + nuevos
    if nuevos:
        almacen.guardar_jsonl(todos, jsonl)
    if todos and consultadas - hechas:
        meta.write_text(json.dumps({"fuentes": sorted(hechas | consultadas)}), encoding="utf-8")
    hilos = [h for h in todos if h.get("fuente", "reddit") in fuentes]

    if not hilos:
        print("ERROR sin hilos")
        sys.exit(1)

    texto = almacen.generar_extracto(
        tema, hilos, modo["hilos"], modo["comentarios"], modo["max_chars"],
        " ".join(claves) if claves else (args.tema or ""),
    )
    carpeta.mkdir(parents=True, exist_ok=True)
    extracto.write_text(texto, encoding="utf-8")

    conteo = Counter(h.get("fuente", "reddit") for h in hilos)
    por_fuente = ", ".join(f"{f} {conteo[f]}" for f in todas_las_fuentes() if conteo[f])
    linea = f"OK {len(hilos)} hilos · {len(texto)} caracteres · {extracto.as_posix()} · {por_fuente}"
    if motivos:
        detalle = ", ".join(f"{m}×{c}" for m, c in motivos.most_common())
        linea += f" · {sum(motivos.values())} fallidos ({detalle})"
    if cache:
        linea += " · caché"
    print(linea)
