# Análisis de los prototipos

Tamiz reúne en un solo programa los experimentos de la carpeta que lo contiene. Aquí consta qué hacía cada uno, qué se aprovechó y qué no. Los prototipos siguen intactos.

## Resumen

| Prototipo | Idea que se queda | Problema que impedía usarlo tal cual |
|---|---|---|
| `media_sorter.py` | Índice invertido, votación por desfase, simular/aplicar/deshacer | No ve recortes; una compilación funde grupos |
| `clustering_vids.py` | Extracción en paralelo, comparación vectorizada | Compara todos contra todos y mueve sin vuelta atrás |
| `DEV_MediaAnalyzer` | La definición del objetivo; ORB para rescatar; interfaz de revisión | Pierde archivos con el mismo nombre; la web expone el disco |
| `DEV_VideoClassifier` | Fragmentos y compilaciones; proteger el contenido único | Datos en pickle; recorte de bandas por fotograma |
| `Video-Clasiffier` | Atraer por ejemplos; medir los fps reales | El centroide con radio máximo no tolera un ejemplo raro |
| `IA-Classifier` | Reglas en cascada | Una consulta a un modelo de visión por archivo y regla |
| `gemini-code-….py`, `script (1).py`, `script (2).py` | Buscar copias de un archivo concreto | El primero no arranca; los otros dependen de una base ajena |

## Detalle

### `media_sorter.py`

El más maduro. Calcula pHash de cuatro regiones, busca con un índice invertido y vota el desfase temporal.

- Compara cada región solo con ella misma, así que un recorte no coincide con nada.
- Ignora las huellas demasiado frecuentes, que son las de los virales.
- Muestrea a 1 fps: dos copias desfasadas medio segundo comparan fotogramas distintos.
- Une por componentes conexas. En el banco 1, las compilaciones y los planos parecidos dejan la precisión en 0,387.
- Elige por resolución y bitrate, y eso premia los reescalados.

### `clustering_vids.py`

Es muy fiable cuando dice que dos videos son iguales (precisión 1,000), pero solo encuentra copias casi exactas: entre el 14 y el 26 % de los pares. No mira el orden de los fotogramas y mueve los archivos a `Cluster_N` sin registro.

### `DEV_MediaAnalyzer`

`docs/descripcion.md` es la mejor definición del problema: calidad, peso, artefactos, completitud y salvaguarda de la información única. De `docs/code_guide.md` vienen las convenciones de este código. También se conserva la detección de tipo por bytes.

Fallos que conviene conocer si se sigue usando:

- `nombre_archivo` es `UNIQUE` y se inserta con `INSERT OR IGNORE`: de dos archivos con el mismo nombre en carpetas distintas, uno desaparece sin aviso.
- El servidor web entrega y borra la ruta que reciba en `?ruta=`, con `debug=True`. Cualquier página abierta en el navegador podría intentar aprovecharlo.
- Los videos se extraen, pero nunca llegan a agruparse.
- Busca el `eps` de DBSCAN por ensayo y error, y encadena parecidos hasta unir cosas sin relación.

### `DEV_VideoClassifier`

`subset_analyzer` aporta la regla central de la decisión: un video contenido en otro sobra, salvo que aporte algo único. Los scripts antiguos clasificaban en copia, complemento y compilación.

- Recorta las bandas fotograma a fotograma, y una escena oscura cambia el recorte a mitad del video.
- Compara a partir de un único fotograma pivote; si ese lleva un rótulo, falla todo.
- `gui` y `legacy/gui` son la misma carpeta salvo los finales de línea.

### `Video-Clasiffier`

- `black-hole.py` atrae archivos hacia un centroide de CLIP con el radio del ejemplo más lejano: un ejemplo raro lo deja pasar todo. Se sustituye por los vecinos más cercanos.
- `value-video.py` mide fotogramas únicos con `mpdecimate`, buena idea que nunca llegó a funcionar porque su expresión regular (`\+d` en vez de `\d+`) no coincide jamás.
- `upscaler.py` (Real-ESRGAN y GFPGAN) queda fuera a propósito. Inventa textura y rostros, y una red entrenada con eso aprende los artefactos del reescalador.

### `IA-Classifier`

Preguntas de sí o no a moondream2, en cascada o anidadas. La estructura de reglas se conserva en `tamiz clasificar`. El modelo se cambia por CLIP, que mira cada archivo una vez y responde a todas las reglas; a cambio, entiende peor las preguntas complejas. Además, los `except AIError` imprimen una variable `e` que no capturan, así que un error del modelo provoca otro y detiene el lote.

### `DEV_VideoAnalyzer`

Una prueba breve de descripciones con BLIP. No forma parte de la limpieza; queda en la lista de ideas pendientes.
