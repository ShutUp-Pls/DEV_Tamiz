# Tamiz

Limpia datasets de video e imagen reunidos por scraping de redes sociales. Encuentra las copias de un mismo contenido, elige las mejores y aparta el resto, para que una red neuronal no entrene cincuenta veces con el mismo viral.

Reconoce copias aunque cambien la marca de agua, el recorte, el formato (16:9 ↔ 9:16), la resolución, el color, los fps, la velocidad o la duración, y aunque estén en espejo o metidas en una plantilla.

**Nunca borra archivos.** Los descartes van a una cuarentena dentro del propio dataset y se recuperan con una orden.

## Instalación

Necesita Python 3.11 o posterior y `ffmpeg`.

```bash
sudo apt install ffmpeg
uv venv && source .venv/bin/activate
uv pip install -e .            # lo esencial: funciona en CPU
uv pip install -e ".[ia]"      # opcional: PyTorch, para --neuronal, atraer y clasificar
uv pip install -e ".[heif]"    # opcional: imágenes HEIC/HEIF
```

## Uso

```bash
tamiz analizar ~/dataset              # indexa, agrupa y propone; no mueve nada
tamiz revisar  ~/dataset              # revisión visual en http://127.0.0.1:8051
tamiz aplicar  ~/dataset              # simula
tamiz aplicar  ~/dataset --confirmar  # mueve los descartes a la cuarentena
tamiz deshacer ~/dataset              # devuelve el último lote a su sitio
tamiz exportar ~/dataset limpio.jsonl --particion 0.9,0.05,0.05
```

Puedes añadir archivos y volver a analizar cuando quieras: solo se procesa lo nuevo. Tras `aplicar` o `deshacer` conviene analizar de nuevo.

Otras órdenes:

| Orden | Para qué sirve |
|---|---|
| `tamiz informe DATASET` | Lista los grupos con el motivo de cada decisión |
| `tamiz similares DATASET ARCHIVO` | Busca copias de un archivo, esté o no en el dataset |
| `tamiz analizar DATASET --neuronal` | Rescata además recortes extremos con la red SSCD |
| `tamiz atraer DATASET --texto "a dog"` | Busca por significado con CLIP; también con `--ejemplos CARPETA` |
| `tamiz clasificar DATASET reglas.toml` | Etiqueta con reglas en cascada escritas en lenguaje natural |

## Qué decide y por qué

Cada archivo recibe uno de tres estados:

- **conservar**: es la mejor copia, o aporta algo que las demás no tienen.
- **descartar**: todo lo que muestra ya está en copias conservadas, con calidad igual o mejor.
- **revisar**: parece sobrar, pero falta una prueba. No se mueve sin tu decisión.

Un grupo puede conservar varios archivos. Si la copia más nítida está recortada y otra peor muestra la escena entera, se quedan las dos. Lo mismo ocurre con dos fragmentos que se complementan.

La nota de calidad no se fía de la resolución declarada: mide el detalle que hay de verdad (un 480p inflado a 1080p no engaña), los rótulos superpuestos, la compresión y los fotogramas únicos por segundo.

En la revisión web puedes corregir cualquier decisión, ver dos copias sincronizadas y marcar «No es copia». Tus decisiones se guardan y mandan sobre las automáticas.

## Resultados medidos

`banco/banco.py` corta una película en escenas, fabrica variantes típicas de redes sociales y mide si se reagrupan bien. Se cuentan pares de archivos: la precisión baja si se mezclan contenidos distintos y la exhaustividad baja si se escapan copias.

| Banco | Tamiz | `media_sorter.py` | `clustering_vids.py`¹ |
|---|---|---|---|
| 1 · 182 archivos, usado para calibrar | P 1,000 · E 0,992 | P 0,387 · E 0,437 | P 1,000 · E 0,259 |
| 2 · 141 archivos, otras escenas | P 1,000 · E 0,990 | P 0,556 · E 0,408 | P 1,000 · E 0,186 |
| 3 · 101 archivos, con zoom al 50 % y plantilla compartida | P 1,000 · E 0,905 | P 0,830 · E 0,371 | P 1,000 · E 0,140 |
| 3, con `--neuronal` | P 1,000 · E 1,000 | – | – |

¹ Solo admite video, así que se mide solo con los videos.

En un i7-11800H, el banco 1 tarda unos 13 s en indexarse y 46 s en analizarse. Buscar coincidencias entre 4.000 videos cortos (con huellas sintéticas) lleva unos 8 s. El coste que manda es decodificar, y crece en proporción a las horas de video.

Ten en cuenta al leer la tabla:

- Todas las escenas salen de una sola película (*Tears of Steel*) y las variantes son artificiales. Un dataset real traerá casos peores; revisa una muestra antes de confirmar.
- Sin `--neuronal` se pierden los recortes que dejan alrededor de la mitad del ancho o menos.
- `--neuronal` tardó unas cinco veces más en analizar el banco 3.

## Configuración

Copia [`tamiz.ejemplo.toml`](tamiz.ejemplo.toml) a `<dataset>/tamiz.toml` y cambia lo que necesites. Lo más útil:

- `extraccion.plantillas`: carpeta con intros y pantallas finales (la de TikTok, por ejemplo) para que no cuenten como contenido común.
- `extraccion.hwaccel = "cuda"`: decodifica en la GPU.
- `geometria.parecido_minimo`: súbelo si ves copias falsas; bájalo si se escapan.
- `decision.*`: cuánto debe aportar una copia para salvarse.

### Reglas para `clasificar`

```toml
[[regla]]
etiqueta = "captura"
si = ["a screenshot of a phone app"]
no = ["a photo", "a frame of a real scene"]
umbral = 0.7

[[regla]]
etiqueta = "interior"
dentro_de = "escena"   # exige una regla anterior con esa etiqueta
si = ["an indoor scene"]
no = ["an outdoor scene"]
```

En cada nivel gana la primera regla que se cumple. CLIP funciona mejor con frases en inglés y comete errores: úsalo para preseleccionar, no como verdad.

## Límites conocidos

- Un filtro de color o un espejo solo se detecta como alteración si la mayoría de las copias no lo lleva.
- Dos cortes distintos de una misma toma fija, sin nada que se mueva, son indistinguibles.
- El audio no se compara: dos doblajes del mismo video se consideran copias.
- La cuarentena vive en el dataset, así que `aplicar` no libera espacio hasta que borres tú `<dataset>/.tamiz/cuarentena`.

## Desarrollo

```bash
uv pip install -e . --group dev
pytest
ruff check .
python banco/banco.py generar pelicula.mp4 /tmp/banco && python banco/banco.py medir /tmp/banco
```

- [Arquitectura](docs/arquitectura.md): las etapas, los datos y las razones de cada elección.
- [Análisis de los prototipos](docs/analisis_de_prototipos.md): qué se tomó y qué se descartó de cada uno.

## Licencia

[AGPL-3.0](LICENSE), la misma de DEV_MediaAnalyzer, el prototipo del que parte el objetivo.
