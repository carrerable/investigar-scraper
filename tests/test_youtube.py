import json
from pathlib import Path

import pytest
from fakes import Resp, Sesion

from reddit_scraper import youtube
from reddit_scraper.reddit import Cliente

FIX = Path(__file__).parent / "fixtures"
BASE = "https://www.googleapis.com/youtube/v3"


@pytest.fixture(autouse=True)
def entorno(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # el archivo de cuota (datos/_cuota_youtube.json) queda en el tmp
    monkeypatch.setenv("YOUTUBE_API_KEY", "k")


def cargar(nombre):
    return json.loads((FIX / nombre).read_text(encoding="utf-8"))


def cliente(*respuestas):
    sesion = Sesion(respuestas)
    return Cliente(user_agent="ua", dormir=lambda s: None, sesion=sesion), sesion


def test_cuota_local(tmp_path):
    ruta = tmp_path / "c.json"
    assert youtube.gastado_hoy(ruta, "2026-01-01") == 0
    youtube.sumar_gasto(100, ruta, "2026-01-01")
    youtube.sumar_gasto(5, ruta, "2026-01-01")
    assert youtube.gastado_hoy(ruta, "2026-01-01") == 105
    assert youtube.gastado_hoy(ruta, "2026-01-02") == 0


def test_buscar_videos():
    c, sesion = cliente(Resp(200, cargar("yt_busqueda.json")), Resp(200, cargar("yt_videos.json")))
    cands = youtube.buscar_videos(c, ["sqlite postgres"], 1740000000)
    assert [x["id"] for x in cands] == ["vid1", "vid2"]  # el resultado de canal no trae videoId
    v1 = cands[0]
    assert v1["titulo"] == "SQLite vs Postgres explained" and v1["score"] == 120 and v1["num_comentarios"] == 40
    assert v1["autor"] == "Canal Uno" and v1["creado_utc"] == 1740823200
    assert cands[1]["score"] == 0 and cands[1]["num_comentarios"] == 0
    assert sesion.llamadas[0][0] == BASE + "/search"
    assert sesion.llamadas[0][1] == {
        "part": "snippet",
        "q": "sqlite postgres",
        "type": "video",
        "order": "relevance",
        "maxResults": 15,
        "publishedAfter": "2025-02-19T21:20:00Z",
    }
    assert sesion.llamadas[1][0] == BASE + "/videos"
    assert sesion.llamadas[1][1] == {"part": "snippet,statistics", "id": "vid1,vid2"}
    assert youtube.gastado_hoy() == 101


def test_buscar_videos_dos_consultas_maximo():
    b = cargar("yt_busqueda.json")
    c, sesion = cliente(Resp(200, b), Resp(200, b), Resp(200, cargar("yt_videos.json")))
    cands = youtube.buscar_videos(c, ["a", "b", "c"], None)
    assert len(cands) == 2 and len(sesion.llamadas) == 3
    assert sesion.llamadas[0][1]["q"] == "a" and sesion.llamadas[1][1]["q"] == "b"
    assert "publishedAfter" not in sesion.llamadas[0][1]
    assert youtube.gastado_hoy() == 201


def test_tope_local():
    youtube.sumar_gasto(7950)
    c, sesion = cliente()
    with pytest.raises(RuntimeError, match="tope"):
        youtube.buscar_videos(c, ["x"], None)
    assert sesion.llamadas == []


def test_falta_clave(monkeypatch):
    monkeypatch.delenv("YOUTUBE_API_KEY")
    c, _ = cliente()
    with pytest.raises(RuntimeError, match="YOUTUBE_API_KEY"):
        youtube.buscar_videos(c, ["x"], None)


def test_403_explica_cuota():
    c, _ = cliente(Resp(403))
    with pytest.raises(RuntimeError, match="cuota"):
        youtube.buscar_videos(c, ["x"], None)


def test_descargar_hilo():
    cand = {"id": "vid1", "titulo": "SQLite vs Postgres explained", "texto": "d", "score": 120,
            "num_comentarios": 40, "creado_utc": 1740823200, "autor": "Canal Uno"}
    c, sesion = cliente(Resp(200, cargar("yt_comentarios.json")))
    h = youtube.descargar_hilo(c, cand, 2)
    assert sesion.llamadas[0][0] == BASE + "/commentThreads"
    assert sesion.llamadas[0][1] == {
        "part": "snippet",
        "videoId": "vid1",
        "order": "relevance",
        "maxResults": 30,
        "textFormat": "plainText",
    }
    assert [x["score"] for x in h["comentarios"]] == [30, 8]  # el de 0 likes se descarta
    assert h["comentarios"][0]["autor"] == "@u1"
    assert h["fuente"] == "yt" and h["id"] == "vid1" and h["lugar"] == "Canal Uno"
    assert h["url"] == "https://www.youtube.com/watch?v=vid1"


def test_obtener_hilos():
    c, sesion = cliente(
        Resp(200, cargar("yt_busqueda.json")), Resp(200, cargar("yt_videos.json")), Resp(200, cargar("yt_comentarios.json"))
    )
    hilos = youtube.obtener_hilos(c, "sqlite vs postgres", ["sqlite postgres"], 5, None, 2)
    assert [h["id"] for h in hilos] == ["vid1"]  # vid2 no es relevante ni tiene comentarios
    assert len(sesion.llamadas) == 3 and youtube.gastado_hoy() == 102


def test_obtener_hilos_salta_comentarios_desactivados():
    c, _ = cliente(Resp(200, cargar("yt_busqueda.json")), Resp(200, cargar("yt_videos.json")), Resp(403))
    assert youtube.obtener_hilos(c, "sqlite vs postgres", ["sqlite postgres"], 5, None, 2) == []


def test_la_clave_va_en_cabecera_y_no_en_la_url():
    c, sesion = cliente(Resp(200, cargar("yt_busqueda.json")), Resp(200, cargar("yt_videos.json")))
    youtube.buscar_videos(c, ["x"], None)
    for url, params, _ in sesion.llamadas:
        assert "key=" not in url
        assert "key" not in (params or {})
    assert sesion.cabeceras == {"X-Goog-Api-Key": "k"}
