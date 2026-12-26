# Tamiz

Limpia datasets de video e imagen reunidos por scraping de redes sociales. Encuentra las copias de un mismo contenido, elige las mejores y aparta el resto, para que una red neuronal no entrene cincuenta veces con el mismo viral.

Reconoce copias aunque cambien la marca de agua, el recorte, el formato (16:9 ↔ 9:16), la resolución, el color, los fps, la velocidad o la duración, y aunque estén en espejo o metidas en una plantilla.

**Nunca borra ni modifica archivos y nunca decide por ti.** Tamiz sugiere qué copias conservar; tú marcas lo que sobra y, grupo a grupo, lo mandas a la papelera del sistema, de donde se puede restaurar.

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
tamiz analizar ~/dataset              # indexa, agrupa y sugiere; no mueve nada
tamiz revisar  ~/dataset              # revisar y limpiar en http://127.0.0.1:8051
tamiz exportar ~/dataset limpio.jsonl --particion 0.9,0.05,0.05
```

Puedes añadir archivos y volver a analizar cuando quieras: solo se procesa lo nuevo.

Otras órdenes:

| Orden | Para qué sirve |
|---|---|
| `tamiz informe DATASET` | Lista los grupos con el motivo de cada sugerencia |
| `tamiz aplicar DATASET --confirmar` | Mueve lo marcado en **todos** los grupos a una cuarentena dentro del dataset; sin `--confirmar`, simula |
| `tamiz deshacer DATASET` | Devuelve a su sitio el último lote de la cuarentena |
| `tamiz similares DATASET ARCHIVO` | Busca copias de un archivo, esté o no en el dataset |
| `tamiz analizar DATASET --neuronal` | Rescata además recortes extremos con la red SSCD |
| `tamiz atraer DATASET --texto "a dog"` | Busca por significado con CLIP; también con `--ejemplos CARPETA` |
| `tamiz clasificar DATASET reglas.toml` | Etiqueta con reglas en cascada escritas en lenguaje natural |

## Qué sugiere y por qué

Lo que conviene **conservar** lleva un símbolo por cada razón, y puede llevar varios. Al pasar el ratón se lee cuál es:

| Símbolo | Qué dice |
|---|---|
| ★ | Es la mejor copia del grupo |
| Gema | Tiene mejor calidad que las otras que se quedan |
| Esquinas | Muestra un encuadre más amplio |
| ✚ | Tiene contenido que no está en otra copia |
| ? | Se queda por prudencia: falta una prueba o llegó al grupo sin compararse |
| Película | La necesita un compilado. Es un botón: lleva a la parte que cubre, y si son varios deja elegir |

Se ven en los televisores, en las pistas, en las tarjetas y en la vista previa de imágenes.

Lo que no lleva ninguno se puede descartar, porque todo lo que muestra ya está en las señaladas, con calidad igual o mejor. Puede haber varias en un grupo: si la copia más nítida está recortada y otra peor muestra la escena entera, se quedan las dos. Lo mismo ocurre con dos fragmentos que se complementan.

La nota de calidad no se fía de la resolución declarada: mide el detalle que hay de verdad (un 480p inflado a 1080p no engaña), los rótulos superpuestos y los fotogramas únicos por segundo. Lo que ocupa o lo comprimido que esté un archivo se enseña, pero no cuenta.

El botón **!** de cada archivo empieza con un cuadro para decidir de un vistazo: sus cifras y, debajo de cada una, la menor y la mayor del grupo. En todas, más es mejor, así que el color siempre dice lo mismo: verde la mayor, rojo la menor y azul las que engañan o parecen peores de lo que son. Después viene el cálculo completo, donde las mismas cifras llevan el mismo color: de dónde sale el detalle real, cada parte de la nota y por qué una resolución, unos fps, un bitrate o un peso engañan.

La menor y la mayor de cada cifra se pueden pulsar: la tarjeta pasa al archivo que la tiene y lo selecciona. La flecha ← vuelve al archivo del que partiste.

Lo que marcas para descartar deja de compararse en ese momento: pierde los colores, y la mayor y la menor pasan a ser las de los que quedan. Si dudas, desmárcalo y vuelve a entrar en la comparación. La nota y los símbolos no cambian al marcar: siguen contando con todo el grupo.

## Revisar y limpiar

Nada sale marcado: por defecto todo se queda. En cada grupo:

1. Pulsa la **✕** de lo que sobra, en el televisor, en la pista o en la tarjeta. Lo marcado se oscurece. «Marcar los que sobran» acepta la sugerencia entera y «Desmarcar todos» la deshace. Si quitaste una copia señalada de la que dependían otras, antes hay que actualizar el grupo con ↻.
2. Pulsa «Mover N a la papelera». Solo afecta a ese grupo.

Si restauras un archivo desde la papelera del sistema, vuelve a su grupo al recargar, sin marcar. Un grupo que se queda con un solo archivo sale de la lista.

Con doble clic en un televisor o en una tarjeta, o con Enter en la imagen elegida, se abre el archivo fuera del navegador: los videos en VLC si está instalado, y lo demás en la aplicación predeterminada del sistema.

La lista de grupos se puede limitar a un tipo y ordenar por número, nombre, archivos o espacio recuperable. La chincheta de cada grupo lo fija arriba, siempre a la vista, sea cual sea el filtro; puedes fijar los que quieras.

También puedes crear grupos, renombrarlos y mover archivos entre los del mismo tipo. Uno nuevo aparece arriba hasta que le pones nombre y entonces pasa a su sitio en la lista. Para mover algo, arrastra una tarjeta, un televisor o el nombre de una pista hasta el grupo, en el panel izquierdo. Para mover **varios a la vez**, selecciónalos como en el escritorio y arrastra cualquiera de ellos: clic para uno, Ctrl para sumar o quitar, Mayús para llegar hasta otro, Ctrl+A para todos, Esc para ninguno, o arrastra desde un hueco o el margen para rodearlos. Vale en televisores, pistas, tarjetas y compilados. Seleccionar no marca nada para descartar.

Al mover o limpiar algo, los grupos afectados quedan **desactualizados**: sus cifras destacadas, sus pistas y su nota siguen como estaban hasta que pulses ↻ o marques algo en ellos. Los grupos que edites o fijes se respetan en los análisis siguientes.

Los símbolos hablan de los compañeros que tenía cada archivo al analizar. El botón **↻ junto a «Tamiz»** los rehace con los grupos tal como están ahora: vuelve a comparar los archivos de cada grupo que ha cambiado, sin mover nada ni tocar lo marcado. Como tiene que abrirlos, puede tardar; mientras tanto la página queda bloqueada y una barra dice por dónde va.

Hay tres grupos que existen siempre. **Videos en espera** e **Imágenes en espera** sirven para apartar archivos mientras decides: se ven sus medidas, pero no compiten, no llevan sugerencias y no se limpian. El tercero es **Compilados**.

Los grupos de videos se ven como **pistas**: cada video es una barra fija en una línea de tiempo común, colocada donde coincide su contenido. Encima se ven todos los videos, y se reproducen a la vez. Lo relleno coincide con otra pista en ese momento; lo rayado solo está en esa. Bajo cada nombre, las cifras que destacan van en color: verde la mayor, rojo la menor y azul las que engañan, como un 1080p con menos detalle real que un 720p. Al pasar el ratón se explica por qué. Si falta el video completo, las partes que se solapan dibujan su recorrido.

Los formatos que el navegador no sabe leer (HEVC, AVI, WMV, FLV, TS, GIF…) se convierten sobre la marcha con ffmpeg, que lleva los mismos decodificadores que VLC, y se señalan con «convertido». Solo cambia lo que se ve: el archivo y sus medidas son los originales. Lo convertido se guarda en `<dataset>/.tamiz/reproducibles`, hasta 2 GB, y puedes borrarlo cuando quieras.

Los videos se reparten en páginas de 1, 2, 4, 6… hasta verlos todos. Arrastra uno sobre otro, o una pista sobre un televisor, y los dos videos se cambian el sitio aunque estén en páginas distintas; si arrastras varios, se colocan juntos a su lado (la colocación dura hasta recargar) y mueve la barra que los separa de las pistas para repartir el espacio. También se mueven la barra del panel izquierdo y la de la vista previa de imágenes; doble clic las devuelve a su sitio.

En los grupos de imágenes, cada tarjeta lleva en esos mismos colores su resolución, su peso, su detalle real y su nota; la limpieza y el encuadre solo salen si destacan. La vista previa está siempre a la derecha. El marco es fijo y todas se ven a la misma escala; cambia de una a otra con las flechas del teclado, pasando el ratón por las tarjetas o con la rueda sobre la imagen. Arrastra una tarjeta sobre otra para intercambiarlas y dejar juntas las que quieras comparar; esa colocación dura hasta recargar la página.

### Compilados

Un compilado monta trozos de varios videos, así que no compite con ninguno. Lo que importa es otra cosa: qué partes suyas están ya en otros grupos. Cuando están todas, sobra.

Los que reconoce el análisis caen en el grupo «Compilados». Si se le escapa alguno, arrástralo hasta allí; si se equivoca, arrástralo a un grupo de videos. También puedes repartirlos en grupos propios.

Cada compilado es una línea de tiempo partida en secciones:

- Cada sección lleva la letra y el color del grupo que ya la tiene. Lo rayado en rojo no lo tiene nadie, y se dice si también sale en otro compilado.
- Al pulsar una sección se reproduce junto a la copia que la cubre, las dos en el mismo instante. «Hueco ›» salta a lo que falta.
- Debajo hay una fila por cada video que aporta algo. Su nombre abre el grupo.
- Ctrl y la rueda, o los botones − y ＋, acercan la línea para trabajar con detalle.

Encima de los dos videos, una ★ dice **con cuál se quedaría Tamiz** en esa parte, y el ratón encima, por qué. Los compara solo en los segundos que comparten, con la misma nota que a las copias de un grupo. Es una opinión: no marca nada para descartar.

De cada grupo se elige la copia que más cubre, y esa lleva siempre el símbolo de la película, aunque otra tenga mejor nota: con la más completa hacen falta menos piezas para reunir el compilado entero. Si dos cubren lo mismo, gana la de mejor calidad.

Se sugiere disolver un compilado solo cuando está **entero** en otros videos. Con un 90 % no basta, y lo que marques para descartar deja de contar como fuente en ese momento. No cuentan como hueco los fundidos ni los cortes de menos de un segundo.

#### Sacar clips

La última pista, «Recortar clips», muestra todas las secciones, cubiertas o no. Para elegir qué recortar:

- Pulsa una sección. Con Mayús, el intervalo se estira hasta ella; con Ctrl, se suma otro intervalo.
- O arrastra en la pista para trazar uno libre.
- Ajusta los bordes con las asas, que se pegan a los de las secciones (Alt o la casilla «Imán» lo evitan), escribiendo los tiempos o con «Aquí», que usa el instante que se está viendo.
- Con el teclado, sobre un asa o el intervalo: flechas para 0,1 s, con Mayús 1 s; AvPág y RePág van al borde siguiente y anterior; Intro lo reproduce y Supr lo quita.

Después saca el intervalo de la pista y suéltalo en un grupo: «Videos en espera», cualquiera de videos, uno de compilados o «Nuevo grupo». También puedes elegirlo abajo y pulsar «Crear clip». Si hay varios intervalos, sale un clip de cada uno. La página se bloquea, con una barra de progreso, hasta que terminan.

El clip es un MP4 nuevo junto al compilado, que no cambia, y lleva en el nombre los tiempos de los que sale. Se recodifica con una calidad muy alta, porque es la única forma de cortar en el fotograma exacto. Cuenta desde ese momento: si era lo que le faltaba al compilado, ya se puede disolver.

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
- Las pistas se alinean con huellas tomadas cada cuarto de segundo, así que entre dos copias puede quedar un desfase de una o dos décimas.
- Para reconocer solo un compilado hacen falta al menos dos de sus fuentes en el dataset, y que no tengan nada en común. Los demás hay que arrastrarlos a «Compilados».
- La presentación o la despedida de un compilado cuentan como contenido: si nadie más las tiene, no se ofrece disolverlo. Puedes marcarlo tú; antes de moverlo se avisa de que se pierde algo.
- Saltar a un punto nuevo de un video convertido tarda alrededor de un segundo; una vez convertido, es inmediato.
- El audio no se compara: dos doblajes del mismo video se consideran copias.
- El espacio no se libera hasta que vacíes la papelera o, si usas `aplicar`, borres tú `<dataset>/.tamiz/cuarentena`.

## Desarrollo

```bash
uv pip install -e . --group dev
pytest
ruff check .
python banco/banco.py generar pelicula.mp4 /tmp/banco && python banco/banco.py medir /tmp/banco
```

- [Cómo contribuir](CONTRIBUTING.md): el formato de los commits.
- [Arquitectura](docs/arquitectura.md): las etapas, los datos y las razones de cada elección.
- [Análisis de los prototipos](docs/analisis_de_prototipos.md): qué se tomó y qué se descartó de cada uno.

## Licencia

[AGPL-3.0](LICENSE), la misma de DEV_MediaAnalyzer, el prototipo del que parte el objetivo.
