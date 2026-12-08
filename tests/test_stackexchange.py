import json
from pathlib import Path

import pytest
from fakes import Resp, Sesion

from reddit_scraper import stackexchange
from reddit_scraper.reddit import Cliente

FIX = Path(__file__).parent / "fixtures"
BASE = "https://api.stackexchange.com/2.3"


@pytest.fixture(autouse=True)
def sin_clave(monkeypatch):
    monkeypatch.delenv("STACKEXCHANGE_KEY", raising=False)


def cargar(nombre):
    return json.loads((FIX / nombre).read_text(encoding="utf-8"))


def cliente(*respuestas, pausas=None):
    sesion = Sesion(respuestas)
    dormir = pausas.append if pausas is not None else (lambda s: None)
    return Cliente(user_agent="ua", dormir=dormir, sesion=sesion), sesion


def test_parsear_sitios():
    assert stackexchange.parsear_sitios(None) == ["stackoverflow"]
    assert stackexchange.parsear_sitios("") == ["stackoverflow"]
    assert stackexchange.parsear_sitios("DBA, superuser,dba") == ["dba", "superuser"]
    assert stackexchange.parsear_sitios("a,b,c,d") == ["a", "b", "c"]
    with pytest.raises(ValueError):
        stackexchange.parsear_sitios("mal sitio!")


def test_buscar_preguntas():
    c, sesion = cliente(Resp(200, cargar("se_busqueda.json")))
    cands = stackexchange.buscar_preguntas(c, ["dba"], ["sqlite postgresql"], 1700000000)
    assert [x["id"] for x in cands] == ["11", "12", "13"]  # el duplicado 11 se descarta
    assert cands[2]["titulo"] == "SQLite vs PostgreSQL & concurrency"
    assert cands[2]["autor"] == "[eliminado]" and cands[0]["autor"] == "gina"
    assert cands[0]["texto"] == "I'm building a small app. SQLite or PostgreSQL?"
    assert cands[0]["num_comentarios"] == 2 and cands[0]["sitio"] == "dba"
    url, params, _ = sesion.llamadas[0]
    assert url == BASE + "/search/advanced"
    assert params == {
        "q": "sqlite postgresql",
        "site": "dba",
        "sort": "relevance",
        "order": "desc",
        "pagesize": 30,
        "filter": "withbody",
        "answers": 1,
        "fromdate": 1700000000,
    }


def test_clave_opcional_y_sin_fromdate(monkeypatch):
    monkeypatch.setenv("STACKEXCHANGE_KEY", "k123")
    c, sesion = cliente(Resp(200, {"items": []}))
    assert stackexchange.buscar_preguntas(c, ["dba"], ["x"], None) == []
    params = sesion.llamadas[0][1]
    assert params["key"] == "k123" and "fromdate" not in params


def test_backoff_se_respeta():
    pausas = []
    c, _ = cliente(Resp(200, {"items": [], "backoff": 5}), pausas=pausas)
    stackexchange.buscar_preguntas(c, ["dba"], ["x"], None)
    assert pausas == [5]


def test_error_total_lanza():
    c, _ = cliente(Resp(400))
    with pytest.raises(RuntimeError, match="400"):
        stackexchange.buscar_preguntas(c, ["dba"], ["x"], None)


def test_descargar_respuestas():
    c, sesion = cliente(Resp(200, cargar("se_respuestas.json")))
    r = stackexchange.descargar_respuestas(c, "dba", ["11", "13"], 2)
    url, params, _ = sesion.llamadas[0]
    assert url == BASE + "/questions/11;13/answers"
    assert params == {"site": "dba", "sort": "votes", "order": "desc", "pagesize": 100, "filter": "withbody"}
    assert [a["score"] for a in r["11"]] == [25, 7]  # la de score 0 no aceptada se descarta
    assert r["11"][0]["texto"] == "[aceptada] Use SQLite. It needs no server.\nsqlite3 app.db"
    assert r["11"][1]["autor"] == "julia" and r["13"][0]["autor"] == "[eliminado]"


def test_obtener_hilos():
    c, sesion = cliente(Resp(200, cargar("se_busqueda.json")), Resp(200, cargar("se_respuestas.json")))
    hilos = stackexchange.obtener_hilos(c, "sqlite vs postgresql", ["sqlite postgresql"], 5, None, 2, sitios=["dba"])
    assert [h["id"] for h in hilos] == ["11", "13"]  # la 12 no es relevante
    h = hilos[0]
    assert h["fuente"] == "se" and h["lugar"] == "dba" and h["num_comentarios"] == 2
    assert h["url"].startswith("https://dba.stackexchange.com/questions/11")
    assert len(h["comentarios"]) == 2 and h["comentarios"][0]["texto"].startswith("[aceptada] Use SQLite.")
    assert len(hilos[1]["comentarios"]) == 1
    assert sesion.llamadas[1][0] == BASE + "/questions/11;13/answers"
