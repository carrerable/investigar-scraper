import json
from pathlib import Path

import pytest

from reddit_scraper import reddit
from reddit_scraper.reddit import Cliente, id_de_url, parsear_hilo

FIX = Path(__file__).parent / "fixtures" / "hilo.json"


def cargar():
    d = json.loads(FIX.read_text(encoding="utf-8"))
    return d["post"], d["comentarios"]


def hilo(min_score, **kw):
    post, coms = cargar()
    return parsear_hilo(post, coms, min_score, **kw)


def test_id_de_url():
    assert id_de_url("https://www.reddit.com/r/x/comments/abc123/titulo/") == "abc123"
    assert id_de_url("https://old.reddit.com/r/x/comments/abc123/titulo/") == "abc123"
    assert id_de_url("https://redd.it/abc123") == "abc123"
    assert id_de_url("https://www.reddit.com/r/x/") is None


def test_parsear_hilo():
    h = hilo(2)
    assert h["id"] == "abc123" and h["subreddit"] == "MechanicalKeyboards"
    assert h["fuente"] == "reddit"
    assert h["nsfw"] is True
    scores = [c["score"] for c in h["comentarios"]]
    assert scores == [50, 20, 10, 5, 3]  # anidado incluido, orden desc, score 1 y "more" fuera
    assert h["comentarios"][1]["profundidad"] == 1
    assert any(c["autor"] == "[eliminado]" for c in h["comentarios"])
    assert len(hilo(2, max_comentarios=2)["comentarios"]) == 2
    assert [c["score"] for c in hilo(15)["comentarios"]] == [50, 20]


class Resp:
    def __init__(self, codigo, datos=None):
        self.status_code = codigo
        self._d = datos

    def json(self):
        return self._d


class Sesion:
    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.llamadas = []
        self.headers = {}

        class Cookies:
            def __init__(s):
                s.valores = {}

            def set(s, k, v, domain=None):
                s.valores[(k, domain)] = v

        self.cookies = Cookies()

    def get(self, url, params=None, timeout=None):
        self.llamadas.append((url, params, timeout))
        return self.respuestas.pop(0)


def test_get_json_reintenta_429_422_y_respeta_ritmo():
    sesion = Sesion([Resp(429), Resp(422), Resp(200, {"ok": 1}), Resp(200, {"ok": 2})])
    pausas = []
    t = [0.0]
    c = Cliente(user_agent="ua", dormir=pausas.append, reloj=lambda: t[0], sesion=sesion)
    assert c.get_json("u1") == {"ok": 1}
    assert pausas[0] == 10 and pausas[2] == 10  # esperas de reintento
    pausas.clear()
    t[0] = 1.0
    assert c.get_json("u2") == {"ok": 2}
    assert pausas == [pytest.approx(0.5)]
    assert sesion.llamadas[0][2] == 20


def test_get_json_error():
    c = Cliente(user_agent="ua", dormir=lambda s: None, sesion=Sesion([Resp(403)]))
    with pytest.raises(RuntimeError, match="403"):
        c.get_json("u")


def test_buscar_pullpush_y_fallo_devuelve_vacio():
    sesion = Sesion([Resp(200, {"data": [{"permalink": "/r/x/comments/a1/t/"}, {}]}), Resp(403)])
    c = Cliente(user_agent="ua", dormir=lambda s: None, sesion=sesion)
    assert reddit.buscar(c, "tema", 5) == ["https://www.reddit.com/r/x/comments/a1/t/"]
    assert sesion.llamadas[0][0] == reddit.PULLPUSH and sesion.llamadas[0][1] == {"q": "tema", "size": 5}
    assert reddit.buscar(c, "tema", 5) == []


def test_descargar_hilo_arctic_shift():
    post, coms = cargar()
    sesion = Sesion([Resp(200, {"data": [post]}), Resp(200, {"data": coms})])
    c = Cliente(user_agent="ua", dormir=lambda s: None, sesion=sesion)
    h = reddit.descargar_hilo(c, "https://www.reddit.com/r/x/comments/abc123/t/", 2)
    assert h["id"] == "abc123" and len(h["comentarios"]) == 5
    assert sesion.llamadas[0][1] == {"ids": "abc123"}
    assert sesion.llamadas[1][1] == {"link_id": "abc123", "limit": 200}


def test_buscar_en_subs():
    def post(i):
        return {"id": i, "title": "t"}

    sesion = Sesion([
        Resp(200, {"data": [post("a"), post("b")]}),
        Resp(403),
        Resp(200, {"data": [post("b"), post("c")]}),
        Resp(200, {"data": []}),
    ])
    c = Cliente(user_agent="ua", dormir=lambda s: None, sesion=sesion)
    posts = reddit.buscar_en_subs(c, ["s1", "s2"], ["k1", "k2"], 123)
    assert [p["id"] for p in posts] == ["a", "b", "c"]
    url, params, _ = sesion.llamadas[0]
    assert url.endswith("/api/posts/search")
    assert params["subreddit"] == "s1" and params["query"] == "k1" and params["after"] == 123
    assert params["limit"] == 100 and params["sort"] == "desc" and "num_comments" in params["fields"]
    sesion2 = Sesion([Resp(200, {"data": []})])
    reddit.buscar_en_subs(Cliente(user_agent="ua", dormir=lambda s: None, sesion=sesion2), ["s"], ["k"], None)
    assert "after" not in sesion2.llamadas[0][1]
