import requests

from reddit_scraper import cli


def test_motivo_de_no_imprime_la_url_ni_la_clave():
    resp = requests.Response()
    resp.status_code = 403
    resp.url = "https://www.googleapis.com/youtube/v3/search?q=x&key=SECRETO123"
    e = requests.HTTPError("403 Client Error: Forbidden for url: " + resp.url, response=resp)
    assert cli.motivo_de(e) == "HTTPError 403"
    e2 = requests.ConnectionError("HTTPSConnectionPool: Max retries exceeded with url: /v3/search?key=SECRETO123")
    assert "SECRETO123" not in cli.motivo_de(e2)
    assert cli.motivo_de(e2) == "ConnectionError"


def test_motivo_de_quita_query_en_otras_excepciones():
    e = RuntimeError("fallo en https://api.example.com/x?key=SECRETO123&b=2 otra vez")
    texto = cli.motivo_de(e)
    assert "SECRETO123" not in texto and "fallo en" in texto
    assert cli.motivo_de(RuntimeError("HTTP 403")) == "HTTP 403"


def test_la_linea_final_no_contiene_la_clave(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("YOUTUBE_API_KEY", "SECRETO123")

    def falla(*a, **k):
        raise requests.ConnectionError("error con url ...?key=SECRETO123")

    monkeypatch.setattr(cli.youtube, "obtener_hilos", falla)
    monkeypatch.setattr(cli, "Cliente", lambda *a, **k: object(), raising=False)
    try:
        cli.main(["--tema", "x", "--fuentes", "yt", "--forzar"])
    except SystemExit:
        pass
    salida = capsys.readouterr()
    assert "SECRETO123" not in salida.out + salida.err
