import json
from pathlib import Path

import pytest
from fakes import Resp, Sesion

from reddit_scraper import hackernews
from reddit_scraper.reddit import Cliente

FIX = Path(__file__).parent / "fixtures"


def cargar(nombre):
    return json.loads((FIX / nombre).read_text(encoding="utf-8"))


def cliente(*respuestas):
    sesion = Sesion(respuestas)
    return Cliente(user_agent="ua", dormir=lambda s: None, sesion=sesion), sesion


def test_buscar_historias():
    c, sesion = cliente(Resp(200, cargar("hn_busqueda.json")))
    cands = hackernews.buscar_historias(c, ["sqlite postgres"], 1600000000)
    assert [x["id"] for x in cands] == ["101", "102", "103"]  # el duplicado 101 se descarta
    assert cands[0]["texto"] == "I'm choosing between SQLite and Postgres for a small app."
    assert cands[0]["score"] == 120 and cands[0]["num_comentarios"] == 4 and cands[0]["autor"] == "ana"
    assert cands[2]["autor"] == "[eliminado]"
    url, params, _ = sesion.llamadas[0]
    assert url == "https://hn.algolia.com/api/v1/search"
    assert params == {
        "query": "sqlite postgres",
        "tags": "story",
        "hitsPerPage": 30,
        "numericFilters": "num_comments>1,created_at_i>1600000000",
    }
    c2, sesion2 = cliente(Resp(200, {"hits": []}))
    assert hackernews.buscar_historias(c2, ["x"], None) == []
    assert sesion2.llamadas[0][1]["numericFilters"] == "num_comments>1"


def test_buscar_historias_error_total():
    c, _ = cliente(Resp(403))
    with pytest.raises(RuntimeError, match="403"):
        hackernews.buscar_historias(c, ["x"], None)


def test_buscar_historias_error_parcial_no_corta():
    c, _ = cliente(Resp(403), Resp(200, cargar("hn_busqueda.json")))
    assert len(hackernews.buscar_historias(c, ["a", "b"], None)) == 3


def test_descargar_hilo():
    cand = {"id": "101", "titulo": "t", "texto": "x", "score": 120, "num_comentarios": 4,
            "creado_utc": 1700000000, "autor": "ana"}
    c, sesion = cliente(Resp(200, cargar("hn_item.json")))
    h = hackernews.descargar_hilo(c, cand)
    assert sesion.llamadas[0][0] == "https://hn.algolia.com/api/v1/items/101"
    assert h["fuente"] == "hn" and h["lugar"] == "HN" and h["url"] == "https://news.ycombinator.com/item?id=101"
    assert [x["autor"] for x in h["comentarios"]] == ["carl", "fran", "dana", "erin"]
    assert [x["profundidad"] for x in h["comentarios"]] == [0, 0, 1, 1]
    assert h["comentarios"][0]["texto"] == "Use SQLite until you need more.\nIt is simple & fast."
    assert all(x["score"] is None for x in h["comentarios"])
    c2, _ = cliente(Resp(200, cargar("hn_item.json")))
    assert len(hackernews.descargar_hilo(c2, cand, max_comentarios=2)["comentarios"]) == 2


def test_obtener_hilos_salta_fallos():
    c, sesion = cliente(
        Resp(200, cargar("hn_busqueda.json")), Resp(200, cargar("hn_item.json")), Resp(404)
    )
    hilos = hackernews.obtener_hilos(c, "sqlite vs postgres", ["sqlite postgres"], 5, None, 2)
    assert [h["id"] for h in hilos] == ["101"]  # 103 da 404 y se salta; 102 no es relevante
    assert [x[0] for x in sesion.llamadas[1:]] == [
        "https://hn.algolia.com/api/v1/items/101",
        "https://hn.algolia.com/api/v1/items/103",
    ]
