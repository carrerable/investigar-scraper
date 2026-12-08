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

    def get(self, url, params=None, timeout=None, headers=None):
        self.llamadas.append((url, params, timeout))
        self.cabeceras = headers
        return self.respuestas.pop(0)
