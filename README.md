# Tamiz

Limpia datasets de video e imagen reunidos por scraping de redes sociales. Encuentra las copias de un mismo contenido, las compara y te deja apartar las que sobran, para que una red neuronal no entrene cincuenta veces con el mismo viral.

Reconoce copias aunque cambien la marca de agua, el recorte, el formato (16:9 ↔ 9:16), la resolución, el color, los fps, la velocidad o la duración, y aunque estén en espejo o metidas en una plantilla.

**Nunca borra archivos y nunca decide por ti.** Tamiz mide y compara, pero no dice con cuál quedarse. Lo que elijas va a la papelera del sistema, y con Ctrl+Z vuelve a su sitio. Lo mismo ocurre con el original si pides recortar un compilado sobre sí mismo.

## Instalación

Necesita Python 3.11 o posterior y `ffmpeg`.

```bash
sudo apt install ffmpeg
uv venv && source .venv/bin/activate
uv pip install -e .            # lo esencial: funciona en CPU
uv pip install -e ".[ia]"      # opcional: PyTorch, para --neuronal, atraer, clasificar y «Lo que aparece»
uv pip install -e ".[heif]"    # opcional: imágenes HEIC/HEIF
```

## Uso

```bash
tamiz revisar  ~/dataset              # analizar, revisar y limpiar en http://127.0.0.1:8051
tamiz analizar ~/dataset              # solo el análisis, sin abrir la web; no mueve nada
tamiz exportar ~/dataset limpio.jsonl --particion 0.9,0.05,0.05
```

Con `revisar` basta para empezar: si la carpeta está sin analizar, se abre por [el circuito](#el-circuito), donde el análisis se hace paso a paso. Puedes añadir archivos y volver a analizar cuando quieras: solo se procesa lo nuevo.

Otras órdenes:

| Orden | Para qué sirve |
|---|---|
| `tamiz informe DATASET` | Lista los grupos y lo que mide cada archivo |
| `tamiz deshacer DATASET` | Devuelve lo que una versión anterior apartó en su cuarentena |
| `tamiz similares DATASET ARCHIVO` | Busca copias de un archivo, esté o no en el dataset |
| `tamiz analizar DATASET --neuronal` | Rescata además recortes extremos con la red SSCD |
| `tamiz atraer DATASET --texto "a dog"` | Busca por significado con CLIP; también con `--ejemplos CARPETA` |
| `tamiz clasificar DATASET reglas.toml` | Etiqueta con reglas en cascada escritas en lenguaje natural |

## Qué dice de cada archivo

Al lado de cada pista, televisor y tarjeta hay un **símbolo por cada cosa en la que destaca** el archivo frente a su grupo. El dibujo dice de qué se trata, y el color, cómo:

- **Verde**: es el que más tiene.
- **Rojo**: es el que menos.
- **Azul**: un caso curioso. La cifra engaña, como un 1080p con menos detalle real que un 720p, o parece peor de lo que es.

| Símbolo | De qué habla |
|---|---|
| Reloj | Duración |
| Pantalla con esquinas | Resolución |
| Dos fotogramas | Fps |
| Barras | Bitrate |
| Gema | Detalle real |
| Cuadrícula | Píxeles efectivos |
| Gota | Limpieza: grano y rótulos superpuestos |
| Esquinas | Encuadre: cuánta escena muestra |
| Aguja | Nota |
| ✚ | Contenido propio, que no está en otra copia |
| Dos hojas | Es la copia exacta de otro archivo |
| Dos triángulos | Alterado: está en espejo o con otro color que la mayoría |
| ? | Falta por confirmar que sea copia de los demás |
| Película, en ámbar | Cubre parte de un compilado. Lleva a esa parte, y si son varias deja elegir |

Al pasar el ratón se lee la cifra, y al pulsarlo se abre **solo esa**: su valor, la menor y la mayor del grupo y de dónde sale. El botón **!** las reúne todas.

En lo que muchos empatan no se distinguen. **«Solo símbolos decisivos»**, arriba a la derecha, oculta los símbolos que llevan dos archivos o más y deja los que solo tiene uno. No son los más importantes, solo los que diferencian: por eso se pueden volver a ver todos.

La nota de calidad no se fía de la resolución declarada: mide cuánto ocupan los bordes al pasar de un lado a otro (un 480p inflado a 1080p no engaña), el grano, los rótulos superpuestos y los fotogramas únicos por segundo. Entre una copia lisa y definida y otra con más píxeles pero granulada, gana la lisa. Lo que pesa un archivo no cuenta.

La tarjeta del **!** empieza con un cuadro: sus cifras y, debajo de cada una, la menor y la mayor del grupo. En todas, más es mejor, así que el color siempre dice lo mismo: verde la mayor, rojo la menor y azul las que engañan o parecen peores de lo que son. Después viene el cálculo completo, donde las mismas cifras llevan el mismo color: de dónde sale el detalle real, cada parte de la nota y por qué una resolución, unos fps o un bitrate engañan.

La menor y la mayor de cada cifra se pueden pulsar: la tarjeta pasa al archivo que la tiene y lo selecciona. La flecha ← vuelve al archivo del que partiste.

## Revisar y limpiar

1. Selecciona lo que sobra: un clic en su televisor, su pista o su tarjeta, y con Ctrl o Mayús, varios.
2. Pulsa **«Mover N a la papelera»**, que dice cuánto ocupa, o la tecla **Supr**, que hace lo mismo pero antes pregunta. El botón solo pregunta si vas a vaciar el grupo o a perder algo que no está en otro sitio.

### Deshacer

**Ctrl+Z** deshace lo último que hiciste, en el grupo que sea: eliminar, mover, renombrar, crear o recortar, y también lo que hagas con las carpetas. Lo eliminado vuelve de la papelera a su sitio y a su grupo.

El **reloj** junto a «Renombrar» abre el historial del grupo. Al pulsar un paso, el grupo queda como estaba justo después, sin tocar los demás. Lo deshecho sigue en la lista y se puede rehacer, hasta que hagas un cambio nuevo. Si para volver a un paso hay que cambiar también algo que hiciste después en otro grupo, te lo dice y te pregunta.

Se recuerdan los últimos 300 cambios, aunque cierres Tamiz. Lo que ya no esté en la papelera no se puede recuperar, y se avisa. Traer archivos de la papelera solo funciona en Linux; en otros sistemas, restáuralos desde ella y Tamiz los reconoce.

### El ojo: con quién se compara

A la izquierda de cada pista, y en la esquina de cada tarjeta, un ojo cambia entre tres estados:

| Estado | Ojo | Qué hace |
|---|---|---|
| Visible | Abierto | Lo normal |
| Opaco | Con una línea | Se ve atenuado y no cuenta en la comparación |
| Oculto | Con dos líneas en cruz | Tampoco cuenta y, además, deja libre su televisor. Su pista se oscurece |

Al apartar uno, los símbolos y los colores pasan a hablar de los que quedan. Así se ve cuál es el siguiente en cualquier cifra: aparta al primero un momento. La nota no cambia, porque cuenta con todo el grupo. Con varios seleccionados, el ojo de cualquiera vale para todos.

Es solo una forma de mirar: no mueve nada, y al recargar la página todo vuelve a ser visible.

### Grupos, cajas y salas

El panel izquierdo tiene tres clases de sitios:

| | Qué pasa dentro | Cuáles hay |
|---|---|---|
| **Grupo** | Los archivos se miden unos frente a otros. Lo que entra o sale cambia la comparación | Los que encuentra el análisis y los que crees tú |
| **Caja** | Nada: cada archivo está a solas. Es un lugar de paso | De videos, de imágenes y mixta |
| **Sala** | Lo que haga esa sala, con una vista hecha para eso | Compilados |

Las cajas y las salas están siempre ahí: no se crean ni se quitan.

A la **caja de videos** y a la **caja de imágenes** llega solo todo lo que no es de ningún grupo. A la **caja mixta** solo llega lo que lleves tú, sea video o imagen. Las tres sirven para apartar archivos mientras decides. Si en un análisis posterior aparece una copia de algo que llegó solo, forma grupo con ella; lo que dejaste tú se queda.

Las cajas usan la misma [vista](#la-vista) que los grupos, pero de cada archivo se leen solo sus propias medidas: sin nota, sin símbolos de comparación y sin decir si coincide con otro. Tampoco hay ojo, porque no hay a quién apartar, y cada pista empieza en cero. Solo puede aparecer la película en ámbar, que lleva a la sala si alguna de sus partes está en un compilado. De una caja no se elimina nada: lleva antes el archivo a un grupo.

La sala de **[Compilados](#compilados)** es un laboratorio: metes un video y ves si todas sus partes están ya en otros archivos. Las salas son lo único con una vista propia.

### La vista

Todos los grupos y las cajas se ven igual, tengan videos, imágenes, las dos cosas o nada. La vista tiene tres secciones:

| Sección | Qué enseña |
|---|---|
| **Tarjetas** | Una por archivo, con sus medidas |
| **Televisores** | Los archivos en grande, a la vez |
| **Pistas** | Cada archivo sobre una línea de tiempo común |

Arriba, en el centro, hay una **cápsula** por sección, encendida si está a la vista:

- **Arrástrala** hasta donde quieras la sección. Antes de soltar se ve el sitio que ocuparía: un lado de otra sección o, pegándote al borde, un lado entero de la vista. Si ya estaba, se cambia de sitio, y si la sueltas en el centro de otra, se intercambian. También puedes arrastrar la sección por su título.
- **Púlsala** para abrir la sección donde estaba, o para cerrarla. También se cierra con su ✕. Siempre queda al menos una.
- **Los bordes** entre secciones reparten el espacio; con doble clic, mitad y mitad.

La disposición y el número de televisores se recuerdan, y son los mismos en todos los grupos y cajas.

### La lista de grupos

Si restauras un archivo desde la papelera del sistema, vuelve a su grupo al recargar. Un grupo que has limpiado sigue en la lista aunque le quede un solo archivo, para poder reunirlo con otros. Si se queda solo sin que lo limpies tú, porque sus copias han desaparecido, el archivo pasa a su caja, salvo que hayas editado o fijado el grupo.

Con doble clic en un televisor o en una tarjeta, o con Enter en el archivo que se está mirando, se abre fuera del navegador: los videos en VLC si está instalado, y lo demás en la aplicación predeterminada del sistema.

El **buscador** encuentra un grupo por lo que recuerdes de él: su número («162» lo pone el primero), un trozo de su nombre, aunque le falten tildes o tenga una errata, o el nombre de un archivo que contenga. Busca en todos los grupos mientras escribes, e Intro abre el primero. Si ha salido por un archivo, al abrir el grupo se va directo a él.

La lista se puede limitar a los grupos de solo videos, de solo imágenes o con las dos cosas, y ordenar por número, nombre, archivos o por lo que ocupan. Mientras buscas u ordenas por parecido, el orden dice «Por coincidencia» o «Por parecido»; elige cualquiera para volver a la lista normal. La chincheta de cada grupo lo fija arriba, siempre a la vista, sea cual sea el filtro; puedes fijar los que quieras.

También puedes crear grupos, renombrarlos y mover archivos entre ellos. En un grupo caben videos e imágenes juntos. Uno nuevo aparece arriba hasta que le pones nombre y entonces pasa a su sitio en la lista. Para mover algo, arrastra una tarjeta, un televisor o el nombre de una pista hasta el grupo, en el panel izquierdo. Para mover **varios a la vez**, selecciónalos como en el escritorio y arrastra cualquiera de ellos: clic para uno, Ctrl para sumar o quitar, Mayús para llegar hasta otro, Mayús y las flechas para ir ampliando o encogiendo la selección, Ctrl+A para todos, Esc para ninguno, o arrastra desde un hueco o el margen para rodearlos. Vale en televisores, pistas, tarjetas y compilados.

Al mover o limpiar algo, los grupos afectados quedan **desactualizados**: sus símbolos, sus pistas y su nota siguen como estaban hasta que ejecutes «Cifras y pistas» en [el circuito](#el-circuito) o uses un ojo en ellos. Los grupos que edites o fijes se respetan en los análisis siguientes.

Las medidas salen de comparar cada archivo con los compañeros que tenía al analizar. «Volver a evaluar», también en el circuito, las rehace con los grupos tal como están ahora: vuelve a comparar los archivos de cada grupo que ha cambiado, sin mover nada. Como tiene que abrirlos, puede tardar.

En las **pistas**, cada video de un grupo es una barra fija en una línea de tiempo común, colocada donde coincide su contenido. Lo relleno coincide con otra pista en ese momento; lo rayado solo está en esa. Si falta el video completo, las partes que se solapan dibujan su recorrido.

Los **televisores** siguen a las pistas, y todos se reproducen a la vez. Si cierras las pistas, sale una barra sencilla en los propios televisores: cada video empieza entonces en su principio. Los botones son los mismos: uno reproduce y pausa, y el otro detiene y vuelve al principio.

Una imagen que es un fotograma de un video va al **grupo de ese video**, aunque esté reducida, recortada o en espejo. Tiene su televisor, siempre encendido, y en su pista, una miniatura en el instante del que salió: al pulsarla, los videos van a ese punto y se pueden comparar.

Los formatos que el navegador no sabe leer (HEVC, AVI, WMV, FLV, TS, GIF…) se convierten sobre la marcha con ffmpeg, que lleva los mismos decodificadores que VLC, y se señalan con «convertido». Solo cambia lo que se ve: el archivo y sus medidas son los originales. Lo convertido se guarda en `<dataset>/.tamiz/reproducibles`, hasta 2 GB, y puedes borrarlo cuando quieras.

De entrada se ven dos televisores. En la lista puedes elegir uno, cualquier número par o todos, y escribiéndolo vale cualquiera, hasta 36. Lo que no cabe se reparte en páginas, que se pasan con ‹ ›, con la rueda sobre los televisores o con las flechas del teclado.

Al pulsar una tarjeta o una pista, los televisores van a ese archivo. Si todo son imágenes, basta pasar el ratón por las tarjetas: con un solo televisor se comparan de un vistazo, y en un grupo todas se ven a la misma escala. Arrastra una tarjeta, una pista o un televisor sobre otra tarjeta u otro televisor y los dos archivos se cambian el sitio; si arrastras varios, se colocan juntos a su lado. Esa colocación dura hasta recargar la página, y no cambia el orden ni los números de las pistas.

**La lupa**, el botón junto al título de los televisores, amplía tres veces lo que hay bajo el ratón, en todos los televisores a la vez y en el mismo punto de cada uno, también mientras se reproducen. Está además en los compilados. Se quita con el mismo botón.

**Para acercar la imagen entera**, pellizca en el panel táctil, o usa Ctrl y la rueda, sobre lo que quieras acercar:

- Los televisores. Se acercan todos a la vez y al mismo sitio, y en un grupo siguen así al pasar de página, para comparar el mismo punto.
- La línea de tiempo, la de las pistas y la de los compilados.

Una vez cerca, se recorre con dos dedos; las imágenes y los videos, también arrastrando. El botón «×2,5» de la esquina, o «Ver entera» en la línea, lo dejan como estaba. Con los videos acercados, para llevarte uno a otro grupo arrástralo por su pie.

### El circuito

El botón **↻ junto a «Tamiz»** abre un diagrama con todos los procesos: qué necesita cada uno, qué le llega y si está al día. Se pone en ámbar cuando hay alguno por ejecutar.

- **Una pieza pendiente** tiene su botón. Si antes le faltan otras, el botón dice cuántas y las ejecuta en orden.
- **«Poner todo al día»** ejecuta solo lo que haga falta, desde un archivo nuevo hasta la revisión.
- **Las palancas** ponen o quitan lo opcional: rescatar recortes con IA y llevar las carpetas al disco.
- Al pasar el ratón por una pieza, abajo se lee qué hace, por qué está así y cuándo se ejecutó por última vez.

| Pieza | Qué hace | Cuándo hay que ejecutarla |
|---|---|---|
| Indexar | Lee los archivos y guarda su huella | Hay archivos nuevos o cambiados |
| Buscar copias | Compara las huellas | Hay archivos sin comparar |
| Rescatar recortes | Busca copias muy recortadas con IA. Equivale a `--neuronal` | Tiene la palanca puesta y hay coincidencias nuevas |
| Agrupar | Forma los grupos y reconoce los compilados | Han cambiado las coincidencias o has movido compilados |
| Evaluar | Mide las copias y lleva los grupos a la revisión | Hay grupos nuevos |
| Volver a evaluar | Vuelve a medir y rehace símbolos y notas | Has movido, creado o limpiado algo |
| Cifras y pistas | Rehace símbolos, pistas y nota con lo ya medido | Lo mismo; es inmediato |
| Carpetas en el disco | Lleva las carpetas al dataset | Algún archivo no se pudo mover |
| Parecidos y Lo que aparece | Preparan el orden por parecido | Nunca hace falta: se hacen solas al usarlas |

Cambiar `tamiz.toml` deja pendiente solo lo que depende de lo cambiado, sin reiniciar nada. Mientras algo trabaja la ventana no se cierra, pero se puede **detener**: lo ya hecho se conserva y la próxima vez sigue desde ahí.

### Carpetas de grupos

Un grupo es un contenido repetido. Cuando ya has decidido con qué te quedas, puedes reunir varios grupos en una **carpeta**, y unas carpetas en otras, con la profundidad que quieras.

- **Elegir**: en el panel izquierdo se seleccionan grupos igual que archivos: Ctrl, Mayús, Mayús y las flechas, Ctrl+A, Esc o rodeándolos desde un hueco. Las teclas actúan donde pulsaste por última vez, el panel o el grupo abierto.
- **Reunir**: con más de uno elegido, «Nuevo grupo» pasa a ser «Nueva carpeta». Cada grupo reunido lleva a su izquierda un bloque con el nombre en vertical.
- **Ordenar**: arrastra los grupos arriba o abajo para cambiarlos de sitio. El orden pasa a ser «A mano» y se guarda. Los que están seguidos y son de la misma carpeta comparten bloque; separados, cada uno lleva el suyo. Cambiar de sitio no mete ni saca a nadie.
- **Meter**: arrastra un grupo, o el bloque de otra carpeta, hasta el bloque de la que lo va a contener.
- **Sacar**: arrástralo hasta el botón de arriba, que mientras tanto dice «Sacar de «…»». Sale un nivel.

Al pulsar un bloque se elige todo lo que contiene y se abre la carpeta. Puede tener también **archivos propios**: arrástralos hasta su bloque. Se ven, se comparan y se limpian como los de cualquier grupo, sin contar con los de los grupos que contiene. Si no tiene ninguno, la vista está vacía.

Las cajas y las salas siempre están aparte: ni se reúnen ni se mueven.

#### Crearlas en el disco

Las carpetas solo existen en Tamiz hasta que activas su interruptor, junto al ↻ de «Tamiz» o en [el circuito](#el-circuito). Desde entonces cada una está también en el dataset, dentro de la que la contiene, con sus archivos y los de sus grupos. Un grupo no se convierte en carpeta, y los que no están en ninguna se quedan donde estaban.

Mientras está activado, cada cambio llega al disco: reunir, sacar, renombrar o mover archivos. También se ponen al día al abrir `tamiz revisar`, por si un análisis ha traído copias nuevas. Al desactivarlo, cada archivo vuelve a donde estaba y las carpetas siguen en Tamiz.

Nunca se pisa nada: si dos archivos se llaman igual, el segundo se numera. Solo se mueven videos e imágenes; si junto a ellos hay otros archivos, como descripciones en `.txt`, se quedan en su sitio.

### ¿En qué otro grupo encajaría?

El botón «Ordenar grupos» de cada tarjeta, y el de los dos círculos de cada pista y el de cada compilado ordenan el panel izquierdo por parecido con ese archivo: primero, el grupo en el que habría entrado de no estar en el suyo. Sirve también con lo que está en una caja, para descubrir que sí tenía grupo. Al elegir un grupo se abre por el archivo que más se le parece, y desde el panel se vuelve al orden de siempre.

El menú es el criterio, y solo ofrece los que sirven para ese archivo:

| Criterio | Qué compara |
|---|---|
| Parecido general | Todo lo demás a la vez |
| Lo que aparece | El significado de la escena, aunque sea otra toma. Necesita `.[ia]` |
| La misma imagen | La huella que usa el análisis para encontrar copias |
| Los mismos detalles | Objetos, texturas o rótulos que coinciden, aunque esté recortado, ampliado o en espejo |
| La misma composición | Formas y luces en los mismos sitios |
| Los mismos colores | La paleta, sin mirar qué se ve |

Solo cambia el orden de la lista: no mueve nada. La primera vez mira todos los archivos del dataset y puede tardar (medio minuto con 3.300); lo guarda, y después es inmediato. Se puede adelantar desde [el circuito](#el-circuito).

### Sacar un fotograma de un video

A veces el video es la propia foto, con más calidad que la captura que alguien le hizo. La cámara de cada pista y de cada televisor abre el fotograma que se está viendo, a su tamaño original. Puedes recortarlo arrastrando sobre él o guardarlo entero. Sale un PNG junto al video, que no cambia, y cae en la caja de imágenes ya medido, como un archivo más del dataset.

### Compilados

Un compilado monta trozos de varios videos, a veces con fotos entre medias, así que no compite con ninguno. Lo que importa es otra cosa: qué partes suyas están ya en otros grupos.

Los que reconoce el análisis caen en la sala «Compilados». Si se le escapa alguno, arrástralo hasta allí; si se equivoca, llévalo a cualquier grupo o caja. Estar en la sala es lo único que los distingue: todo video que entre en ella se mira igual, buscando qué grupos tienen sus partes, y fuera de ella es un video más.

Cada compilado es una línea de tiempo partida en secciones:

- Cada sección lleva la letra y el color del grupo que ya la tiene. Lo rayado en rojo no lo tiene nadie, y se dice si también sale en otro compilado.
- Al pulsar una sección se reproduce junto a la copia que la cubre, las dos en el mismo instante. «Hueco ›» salta a lo que falta.
- Una foto que sale quieta un rato cubre ese rato, si su imagen está en algún grupo.
- Debajo hay una fila por cada archivo que aporta algo. Su nombre abre el grupo.
- Un pellizco, Ctrl y la rueda, o los botones − y ＋, acercan la línea para trabajar con detalle.

Los símbolos de los dos videos dicen **en qué destaca cada uno frente al otro** en esa parte. Se miden solo en los segundos que comparten, igual que las copias de un grupo, y también se pulsan para ver cada cifra.

De cada grupo se elige la copia que más cubre, y esa lleva siempre el símbolo de la película, aunque otra tenga mejor nota: con la más completa hacen falta menos piezas para reunir el compilado entero. Si dos cubren lo mismo, se usa la de mejor nota.

Un compilado dice «Entero en otros archivos» solo cuando lo está del todo: con un 90 % no basta. Si no lo está, antes de llevarlo a la papelera se avisa de lo que se pierde. No cuentan como hueco los fundidos ni los cortes de menos de un segundo.

#### Sacar clips y quitar partes

La última pista, «Recortar clips», muestra todas las secciones, cubiertas o no. Para elegir qué recortar:

- Pulsa una sección. Con Mayús, el intervalo se estira hasta ella; con Ctrl, se suma otro intervalo.
- O arrastra en la pista para trazar uno libre.
- Ajusta los bordes con las asas, que se pegan a los de las secciones (Alt, o apagar el imán de la barra de abajo, lo evitan).
- O con los tiempos de la barra: elige horas, minutos, segundos o milisegundos y usa sus flechas, que con Mayús van de 5 en 5 y si las mantienes pulsadas siguen solas. El corchete de al lado pone el instante que se está viendo.
- Con el teclado, sobre un asa o el intervalo: flechas para 0,1 s, con Mayús 1 s; AvPág y RePág van al borde siguiente y anterior; Intro lo reproduce y Supr lo quita.

Después saca el intervalo de la pista y suéltalo en cualquier grupo o caja menos la de imágenes, o en «Nuevo grupo». También puedes elegirlo en «Llevar a», encima de la línea, y pulsar «Crear clip». Si hay varios intervalos, sale un clip de cada uno. La página se bloquea, con una barra de progreso, hasta que terminan.

El clip es un MP4 nuevo junto al compilado, que no cambia, y lleva en el nombre los tiempos de los que sale. Se recodifica con una calidad muy alta, porque es la única forma de cortar en el fotograma exacto. Cuenta desde ese momento: si era lo que le faltaba al compilado, ya está entero en otros archivos.

Con la misma selección puedes hacer lo contrario: **«Eliminar del video»** crea otro sin esas partes. Así te quedas solo con lo que ningún grupo tiene: si sobra del segundo 3 al 7, selecciónalo y elimínalo. El resultado va al grupo de «Llevar a» y sigue relacionado con el compilado, que no se toca.

**Para quedarte solo con lo respaldado** no hace falta ir parte por parte. A la derecha de la barra hay tres botones: uno quita la selección, otro selecciona lo que no está en ningún otro archivo y el último, las partes cubiertas. Los dos últimos preguntan qué hacer con ellas, si quedarse solo con ellas o quitarlas, y dónde:

- **Crear una copia** en el grupo de «Llevar a». El compilado no cambia.
- **Aplicar a este archivo.** El resultado ocupa su sitio, con su nombre y en su grupo, y el original va a la papelera del sistema. Siempre sale un MP4: si era de otro formato, cambia la extensión.
- **Solo seleccionar**, para seguir ajustando a mano.

## Resultados medidos

`banco/banco.py` corta una película en escenas, fabrica variantes típicas de redes sociales y mide si se reagrupan bien. Se cuentan pares de archivos: la precisión baja si se mezclan contenidos distintos y la exhaustividad baja si se escapan copias.

| Banco | Tamiz | `media_sorter.py` | `clustering_vids.py`¹ |
|---|---|---|---|
| 1 · 182 archivos, usado para calibrar | P 1,000 · E 0,992 | P 0,387 · E 0,437 | P 1,000 · E 0,259 |
| 2 · 141 archivos, otras escenas | P 1,000 · E 0,990 | P 0,556 · E 0,408 | P 1,000 · E 0,186 |
| 3 · 101 archivos, con zoom al 50 % y plantilla compartida | P 1,000 · E 0,905 | P 0,830 · E 0,371 | P 1,000 · E 0,140 |
| 3, con `--neuronal` | P 1,000 · E 1,000 | – | – |

¹ Solo admite video, así que se mide solo con los videos.

En un i7-11800H, el banco 1 tarda unos 13 s en indexarse y 2 minutos en analizarse, buscando también de qué video sale cada imagen. Buscar coincidencias entre 4.000 videos cortos (con huellas sintéticas) lleva unos 8 s. El coste que manda es decodificar, y crece en proporción a las horas de video.

Ten en cuenta al leer la tabla:

- Todas las escenas salen de una sola película (*Tears of Steel*) y las variantes son artificiales. Un dataset real traerá casos peores; revisa una muestra antes de confirmar.
- La tabla es de antes de que las imágenes se agruparan con los videos, y no cuenta esas parejas. `banco.py` ya las cuenta: con los bancos 1 y 2 generados de nuevo desde una copia a 720p sale P 1,000 en los dos y E 0,922 y 0,829. Entre archivos del mismo tipo, lo que se escapa son zooms fuertes; entre imagen y video, además, fotogramas que no se llegan a reconocer.
- Sin `--neuronal` se pierden los recortes que dejan alrededor de la mitad del ancho o menos.
- `--neuronal` tardó unas cinco veces más en analizar el banco 3.

## Configuración

Copia [`tamiz.ejemplo.toml`](tamiz.ejemplo.toml) a `<dataset>/tamiz.toml` y cambia lo que necesites. Lo más útil:

- `extraccion.plantillas`: carpeta con intros y pantallas finales (la de TikTok, por ejemplo) para que no cuenten como contenido común.
- `extraccion.hwaccel = "cuda"`: decodifica en la GPU.
- `geometria.parecido_minimo`: súbelo si ves copias falsas; bájalo si se escapan.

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
- El grano se mide por comparación con las otras copias. Si es leve, o si la escena ya era suave o granulada de origen, la copia con más píxeles puede seguir por delante.
- El grano se mide en casi todas las zonas lisas a la vez, para no confundirlo con una textura. En una escena con mucho desenfoque de movimiento, una copia muy comprimida todavía puede quedar por delante del original.
- Una imagen que aparece en varios videos sin relación entre sí va solo con el más parecido.
- Una imagen sacada en pleno movimiento rápido puede quedarse en la caja de imágenes, porque de cada video se guardan cuatro huellas por segundo. En el banco de pruebas se reunieron con su video las de 29 de 32 escenas. Las demás, arrástralas a su grupo.
- Dos cortes distintos de una misma toma fija, sin nada que se mueva, son indistinguibles.
- Las pistas se alinean con huellas tomadas cada cuarto de segundo, así que entre dos copias puede quedar un desfase de una o dos décimas.
- Para reconocer solo un compilado hacen falta al menos dos de sus fuentes en el dataset, y que no tengan nada en común. Las fotos cubren partes de un compilado, pero no cuentan para reconocerlo. Los demás hay que arrastrarlos a «Compilados».
- Una foto que en el compilado lleva texto animado encima, o que se acerca o se desplaza, queda como hueco.
- La presentación o la despedida de un compilado cuentan como contenido: si nadie más las tiene, el compilado no está entero en otros archivos.
- Saltar a un punto nuevo de un video convertido tarda alrededor de un segundo; una vez convertido, es inmediato.
- El audio no se compara: dos doblajes del mismo video se consideran copias.
- El espacio no se libera hasta que vacíes la papelera. Desde entonces, lo eliminado ya no se puede deshacer.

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
