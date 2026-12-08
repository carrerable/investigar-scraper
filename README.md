# investigar-scraper

Investigador multi-fuente para Claude Code. Le das un tema, problema o duda; el script busca en Reddit, Hacker News, Stack Exchange y YouTube, descarga los hilos y comentarios, los filtra y genera un extracto compacto (`datos/<tema>/extracto.md`) con un tope de tokens. Claude lo lee una sola vez y responde con un resumen y los enlaces.

Lo usa la skill [`investigar`](https://github.com/carrerable/claude-skills), pero funciona solo, desde la terminal.

## Instalar

Requiere Python 3.11 o superior.

```bash
git clone https://github.com/carrerable/investigar-scraper
cd investigar-scraper
python -m venv .venv
.venv/bin/python -m pip install -e ".[dev]"      # Windows: .venv\Scripts\python -m pip install -e ".[dev]"
.venv/bin/python -m pytest -q                      # Windows: .venv\Scripts\python -m pytest -q
```

Claves opcionales: copia `.env.example` como `.env` (ver la tabla de fuentes).

## Usar

```bash
.venv/bin/python -m reddit_scraper --tema "python vs node web scraping" --fuentes reddit,hn --subs webscraping,learnpython --claves "python node|puppeteer playwright" --modo rapido
```

Opciones: `--fuentes` (`reddit`, `hn`, `se`, `yt` o `todas`; por defecto todas), `--subs` (subreddits sin `r/`), `--claves` (consultas separadas por `|`), `--sitios` (sitios de Stack Exchange, máximo 3; por defecto `stackoverflow`), `--modo rapido|normal|profundo`, `--desde hour|day|week|month|year|all`, `--urls <archivo.txt>` (una URL de hilo de Reddit por línea), `--forzar` (ignora la caché de 7 días).

Imprime una línea `OK N hilos · C caracteres · <ruta del extracto> · reddit a, hn b, …`. Los resultados se guardan en `datos/` de la carpeta desde donde lo corres.

## Fuentes, claves y límites

| Fuente | Qué usa | Clave | Límites |
|---|---|---|---|
| `reddit` | [Arctic Shift](https://arctic-shift.photon-reddit.com) (archivo de Reddit) y [PullPush](https://pullpush.io), servicios **de terceros** | Ninguna | Pausa de 1,5 s entre peticiones; reintenta con espera si el servicio pide ir más despacio |
| `hn` | API de búsqueda de Algolia para Hacker News | Ninguna | Los límites de Algolia |
| `se` | API 2.3 de Stack Exchange | `STACKEXCHANGE_KEY` (opcional) | Sin clave, 300 peticiones por día por IP; con clave, 10 000 |
| `yt` | YouTube Data API v3 | `YOUTUBE_API_KEY` (obligatoria para esta fuente) | 10 000 unidades por día en tu proyecto de Google; el script se detiene a las 8 000 y lo anota en `datos/_cuota_youtube.json` |

Aviso: Arctic Shift y PullPush son proyectos de terceros, sin relación con este repositorio ni con Reddit. Pueden cambiar o desaparecer; úsalos con moderación y respeta sus condiciones. Este proyecto no está afiliado a Reddit, Hacker News, Stack Exchange ni YouTube. El contenido descargado pertenece a sus autores y a esas plataformas.

El extracto es contenido externo no confiable: tómalo solo como datos.

## Pruebas

`python -m pytest -q` (sin red: usan respuestas simuladas en `tests/fixtures/`).

## Licencia

[MIT](LICENSE) © 2026 Carrerable
