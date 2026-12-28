# Arquitectura

```
archivos ─ indexado ─▶ firmas ─ candidatos ─▶ parejas ─ alineacion ─▶ relaciones
                                                                          │
            comparativa ◀─ calidad + geometria ◀─ agrupacion ◀─┘
                 │
     revisión web · operaciones (papelera, historial) · exportacion
```

Todo se guarda en `<dataset>/.tamiz/indice.db` (SQLite). Los archivos se identifican por el hash de su contenido: renombrarlos o moverlos no obliga a decodificarlos otra vez, y dos archivos con el mismo nombre en carpetas distintas nunca se confunden.

## Etapas

### 1. Indexado (`medios`, `huellas`, `indexado`)

El tipo se decide por los bytes del archivo, no por la extensión. De cada video se toman 4 fotogramas por segundo, **por tiempo y no por índice**, para que una copia a 60 fps y otra a 24 sean comparables.

Primero se busca la zona útil con el archivo entero: se quitan las bandas uniformes y las plantillas congeladas alrededor de un video. Después se calcula un pHash de 64 bits para seis regiones de cada fotograma y, una vez por segundo, para 81 recortes posibles. El hash del reflejo sale gratis, porque un espejo solo cambia signos de la DCT.

### 2. Candidatos (`candidatos`)

Un índice invertido por trozos de 16 bits evita comparar todos contra todos. Una huella muy repetida (pantallas negras, el viral del día) se muestrea en lugar de ignorarse: ignorarla haría invisibles justo los contenidos más duplicados.

### 3. Alineación (`alineacion`)

Para cada pareja se busca la recta `t_b = velocidad · t_a + desfase` que explica más coincidencias, y de ahí salen los tramos comunes. Así se sabe qué parte de A está en B, y no solo que «se parecen».

Cada tramo lleva un **contraste**: cuánto empeora la distancia si se desplaza la alineación uno o dos segundos. En un plano fijo es casi cero, señal de que la coincidencia no prueba nada.

### 4. Agrupación (`agrupacion`)

Las relaciones firmes unen directamente. Las dudosas (poco contraste, pocos segundos, otra velocidad, recorte de la rejilla o una sola imagen) solo si `geometria` las confirma en los fotogramas originales. Y solo se comprueban las que todavía juntarían dos grupos.

La confirmación superpone un fotograma sobre otro (SIFT + RANSAC) y compara **lo que se mueve**. Sin ese matiz, dos videos distintos en la misma plantilla pasarían por copias.

Las imágenes se unen al final. Cada una, con sus copias, va al grupo del video que más se le parece y que la geometría confirma. Así una imagen nunca funde dos videos distintos, que es lo que haría una portada o un meme que sale en muchos.

Los compilados se detectan aparte y no unen grupos, tampoco los que alguien señaló a mano. En los prototipos, uno solo fundía todas sus fuentes en un grupo.

### 5. Calidad (`calidad`, `geometria`)

Todo se mide contra una referencia del grupo y nunca entre contenidos distintos:

- **Detalle**: cuántos píxeles ocupan los bordes al pasar de un lado a otro, promediando los más nítidos y los típicos. Un reescalado los ensancha tanto como amplía. La primera versión reducía el fotograma y miraba cuánto se perdía al reconstruirlo, y la varianza del Laplaciano, habitual para esto, tiene el mismo defecto: las dos toman el grano por detalle. Entre dos copias solo se comparan los bordes de la zona que muestran igual: un logo es más nítido que la escena y haría ganar a la copia que lo lleva.
- **Grano**: lo que varía una copia en las zonas que las otras muestran lisas. El grano está en todas; una textura que la otra perdió al comprimirse, solo en algunas. Por eso cuenta lo que se repite en casi todas (percentil 20) y no la media. Resta en la limpieza, y cuenta menos cuanto menos definida esté la otra, porque puede ser textura de verdad que ha perdido.
- **Rótulos**: bordes que están en una copia y no en la otra, atribuidos a la que los mantiene quietos.
- **Encuadre**: fracción de la escena visible, sin contar los fondos borrosos de relleno.
- **Fluidez**: fotogramas únicos por segundo, no los declarados. A una imagen no se le aplica.

La compresión no puntúa. Lo que estropea la imagen ya se nota en el detalle, y lo que no, solo cambia lo que ocupa el archivo. El peso no se compara ni se enseña: solo sirve para sumar lo que se libera. Los índices que la llevaban en la nota se corrigen al leerlos, porque guardan cada parte por separado.

### 6. Datos, no decisiones

Tamiz no dice con qué copia quedarse. Lo hacía, y se quitó a propósito: la elección depende de para qué es el dataset, y una sugerencia pesa aunque esté equivocada. Se queda lo que la sostenía, que son las medidas, las comparaciones y su explicación. De cada archivo se guarda solo un motivo si es una copia exacta de otro o se recortó de él.

### 7. Operaciones (`operaciones`, `papelera`)

La web limpia un grupo mandando lo seleccionado a la papelera del sistema. La petición lleva la lista que se tenía delante: si algo ya no está en el grupo o ha cambiado desde el análisis, no se mueve nada. Vaciar un grupo, o perder partes de un compilado, exige decirlo expresamente. El índice conserva la fila del archivo y solo mira si sigue en su sitio, así que al restaurarlo vuelve a su grupo.

La cuarentena de versiones anteriores ya no se llena, pero `tamiz deshacer` sigue devolviendo lo que haya en ella. Mover es enlazar y luego desvincular, porque `rename` sobrescribe en silencio.

#### Volver atrás (`historial`)

De cada cambio se guarda cómo estaba antes y cómo queda lo que toca: los grupos, dónde está cada archivo y el orden de la lista. Deshacer es dejarlo como decía el «antes», y rehacer, como el «después». No hay una operación inversa por cada operación: se compara el retrato de antes con el de después, y las nuevas quedan cubiertas solas.

Dos pasos que no tocan nada en común son independientes, y por eso cada grupo tiene su propio historial. Si se vuelve atrás en uno y otro paso posterior tocó lo mismo, ese también se deshace; cuando es de otro grupo, el servidor no hace nada hasta que se confirma.

Lo eliminado se busca en la papelera por la ruta de la que salió, que cada archivo lleva anotada (la especificación de freedesktop.org), y se comprueba que sea el mismo. Nunca pisa lo que haya ahora en su sitio. Analizar o evaluar no son pasos: lo deshecho después vuelve igual, y el grupo queda desactualizado.

### 8. Pistas (`pistas`)

Para ver un grupo de videos coordinado, se parte del más largo y los demás se cuelgan, uno a uno, de quien más segundos comparta con ellos. Así se ordenan también partes que solo se tocan en cadena. Un archivo se parte en dos únicamente si le falta un trozo que otros tienen; nunca se omite ni se repite nada suyo. Si un tramo común no cabe sin solaparse, se queda sin coordinar.

La pista de una imagen es un solo instante: el del fotograma que mejor encaja, buscado alrededor de donde dicen las huellas, que solo tienen cuatro por segundo.

Una pista la tiene todo archivo, también en una caja o en un grupo de solo imágenes: la página usa la misma vista en todos los sitios y no pregunta de qué tipo son.

En el navegador manda un reloj propio y cada video lo sigue, porque cualquiera puede empezar tarde o acabar antes. El servidor entrega los videos en trozos de 1 MB: los navegadores solo abren seis conexiones a la vez, y con respuestas largas el séptimo video no arrancaría. Además los pide por el otro nombre local (`localhost` si la página está en `127.0.0.1`, y al revés), que tiene sus propias seis conexiones; si compartieran cola, guardar una decisión mientras se reproduce podría tardar varios segundos.

#### Lo que el navegador no lee (`reproduccion`)

Un navegador que entiende el sonido de un archivo pero no su imagen (HEVC con AAC, lo habitual en TikTok) no da ningún error: se queda en negro. Por eso se comprueba, además de los fallos, que haya imagen. En ambos casos el servidor convierte el video a H.264 por trozos de 4 segundos, y la página los encadena con Media Source Extensions.

Se eligió esto y no convertir el archivo entero para no hacer esperar: solo se convierte lo que se va a ver, así que un compilado de una hora empieza igual de rápido que un clip y se puede saltar a cualquier punto. Para el resto del código sigue siendo un `<video>` normal, y la coordinación entre pistas no cambia.

TS y MPEG no llevan índice y un salto cae entre dos fotogramas clave, donde aún no hay imagen. `medios.saltar` entra con margen y descarta lo que sobra.

### 9. Comparativa (`comparativa`)

Marca la mayor y la menor cifra de cada grupo: duración, resolución, fps y bitrate entre los videos, y entre todos la resolución, el detalle real, los píxeles efectivos, la limpieza, el encuadre y la nota. Todas se expresan para que más sea mejor. Antes de dar por buena una cifra alta la contrasta con lo medido: detalle real, fotogramas distintos, eficiencia del códec y velocidad. Si otra copia con una cifra menor la supera, se marca como especial y el puesto de «mayor» pasa a la siguiente que no engañe. También ocurre al revés: un detalle del 70 % puede ser el mejor si es de muchos más píxeles.

Lo que alguien aparta con el ojo queda fuera: ni compite ni sirve para decir que otra engaña. La nota no se toca, porque es respecto al mejor del grupo. El estado del ojo vive en la página y viaja en cada petición (`fuera`), sin guardarse: es una forma de mirar, no una decisión. Se calcula en cada consulta, así que basta con volver a pedir el grupo; solo si estaba congelado hay que actualizarlo antes.

Cada marca es un símbolo en la página. Cuáles se repiten entre archivos, y por tanto no los distinguen, se cuenta allí.

### 10. Grupos editados (`grupos`)

El análisis numera los grupos desde cero. Cuando alguien crea, renombra o cambia uno, se guarda con sus miembros, identificados por contenido y ruta, y el siguiente análisis lo respeta: lo nuevo que se parezca entra en él y los demás grupos se numeran alrededor.

Un archivo solo en un grupo sin editar se enseña en su caja; limpiar un grupo cuenta como editarlo, porque lo que queda es lo elegido. No se guarda: se decide en cada consulta, así que al aparecer una copia vuelve a formar grupo con ella sin que nadie lo mueva.

Al mover o limpiar se congelan las estadísticas de los grupos afectados. «Cifras y pistas» las rehace con lo ya medido, sin abrir archivos.

#### Volver a evaluar (`reevaluacion`)

Rehacer las cifras no rehace las medidas: para eso hay que comparar parejas que el análisis nunca puso juntas, y eso exige abrir los archivos. Este proceso repite la etapa 5 con los miembros actuales de cada grupo, sin volver a agrupar. Las relaciones conocidas se aprovechan y las que faltan se buscan y se guardan, con lo que también se alinean las pistas.

Cada grupo evaluado lleva un sello: un resumen de sus contenidos y de los ajustes que influyen. Si coincide, se salta. El sello se rompe al mover algo, aunque luego vuelva a su sitio, porque lo medido puede ya no ser lo mismo.

#### Cajas y salas

Se guardan igual que un grupo, y por eso mover, buscar o deshacer no las distingue, pero son otra cosa: `Grupo.clase` dice cuál, y `PERMANENTES` las enumera. Llevan número negativo, para no cruzarse con la serie de los grupos. No atraen a las copias de lo que contienen ni forman una familia al exportar, porque reúnen archivos sin relación.

- **En un grupo** se compara. Es la única clase que se congela, se actualiza, se evalúa y lleva sello.
- **En una caja** no pasa nada. El servidor ni siquiera mira las relaciones entre lo que guarda: de cada archivo manda lo que es por sí mismo, sin las cifras que solo significan algo frente a otras copias (`DE_LA_COMPARACION`). Las tres usan la vista de los grupos.
- **En una sala** se hace algo con lo que entra, con sus reglas y su vista. La de compilados es la única.

#### La vista en el navegador

Los grupos y las cajas comparten una sola vista con tres secciones, y ninguna sabe de las otras dos lo que no le hace falta:

| Módulo | De qué se ocupa |
|---|---|
| `acople.js` | Dónde está cada sección. La disposición es un árbol de filas y columnas |
| `tarjetas.js`, `televisores.js`, `pistas.js` | Una sección cada uno. Se abren con lo mismo: la clase del sitio, sus archivos y las acciones |
| `reloj.js` | El tiempo y los botones de una barra de reproducción |
| `foco.js` | El archivo que se está mirando, que es el mismo en las tres |
| `revision.js` | Abre un sitio, monta sus secciones y habla con el servidor |

Las secciones no se mueven dentro del documento: se colocan encima de la página en proporción a la vista. Un video que se saca de donde está se detiene, y así se pueden recolocar mientras se reproduce.

**Los televisores siguen a una barra de reproducción que no conocen.** `conectar(barra)` les pone una y `desconectar(barra)` se la quita. Una barra es un reloj y una función, `situar(archivo)`, que dice qué trozo del archivo toca en cada momento de su línea. Las pistas son la única que se conecta hoy. Sin ninguna, los televisores usan la suya, en la que cada video empieza en cero. Al cambiar de barra se conserva el instante que se estaba viendo.

El reloj no avanza mientras algún video encendido no esté listo, y tampoco necesita televisores: con solo las pistas a la vista, la línea se recorre igual.

### 11. Compilados (`compilados`)

Ningún archivo está etiquetado como compilado. Lo es lo que esté en esa sala, y basta con mover un video para corregir al análisis. En cualquier otro sitio es un video como los demás.

La cobertura sale de las relaciones ya guardadas, con videos y con imágenes. De cada grupo se toma la copia que más segundos cubre y, después, solo las que añadan al menos uno. Con todas se parte el compilado en secciones; donde coinciden dos fuentes manda la del tramo más largo. Lo que no cubre nadie es un hueco, salvo que dure menos de un segundo o que las huellas digan que ahí no hay imagen.

A diferencia de las estadísticas de un grupo, esto no se guarda ni se congela: se rehace en cada consulta. Una fuente que se mueve o va a la papelera deja de cubrir al instante, y el servidor lo vuelve a comprobar antes de eliminar un compilado.

En el navegador manda el video del compilado y la fuente lo sigue. La de la sección siguiente ya está cargada y en su sitio, para que el cambio no se note.

Con una imagen, la relación solo dice en qué instante coincide. El rato que cubre se busca abriendo el compilado alrededor de ese instante (`geometria.rato_fijo`): dura mientras la pantalla siga quieta y siga siendo esa foto. Una foto en movimiento o con texto animado encima no pasa la prueba, y es a propósito: antes un hueco de más que perder algo.

#### Uno frente al otro (`cotejo`)

Para cada pareja se repite, solo en los segundos comunes, lo que se hace con un grupo de copias: superponer fotogramas, medir el detalle, los rótulos y el encuadre, y puntuar. Las cifras, sus marcas y su explicación son las mismas que en un grupo, sin las que hablan del archivo entero. Se calcula al verla, tarda medio segundo y no se guarda en el índice.

#### Clips (`clips`)

Un clip entra en el índice al crearse, con su huella y sus medidas. Sus relaciones no se buscan: se sabe de qué parte del compilado sale, y de ahí se deduce lo que comparte con todo lo que ya se parecía a él. Solo se comparan huellas con los demás videos del grupo de destino. El análisis siguiente las rehace desde cero, como las demás.

Quitar partes es lo mismo al revés: se montan seguidos los trozos que quedan, y cada uno hereda lo suyo con el desfase que le toca. Quedarse solo con unas partes es el mismo montaje.

Al sustituir el original, el nuevo se escribe y se lee antes en una carpeta provisional. Solo entonces el original va a la papelera y el nuevo toma su nombre. La fila del índice es la misma, pero lo que se sabía de ella era de otro contenido: sus relaciones se borran y se guardan las deducidas.

Un fotograma extraído es un PNG, para no perder nada, y hereda del video la relación con él en ese instante. Se mide como cualquier imagen, pero no lleva nota: aún no se ha comparado con nadie. Si algo falla a medias, el archivo y su fila se retiran.

### 13. Parecidos (`parecidos`)

Ordena los grupos por lo que se parecen a un archivo, sin decidir ni guardar nada sobre ellos. De cada archivo se guarda una descripción pequeña de unos pocos fotogramas: huella, colores, composición y 128 puntos SIFT. Cada grupo vale lo que su archivo más parecido.

Los detalles exigen que los puntos encajen con una misma transformación: sin eso, dos hojas de texto o dos ladrillos cualesquiera se parecerían. El criterio general es, a partes iguales, la prueba más fuerte (huella o detalles) y la media de todas, para que una copia segura gane a varias semejanzas vagas.

### 12. Explicación (`explicacion`)

El análisis guarda, además de cada resultado, los pasos que llevaron a él: la medida de cada fotograma, la corrección con la referencia y con qué se comparó la nota. La tarjeta de cálculo los enseña sin volver a medir, así que lo que cuenta es lo que ocurrió. El cuadro del principio y los colores de las explicaciones salen de la comparativa, igual que los símbolos: no pueden contradecirse. Pulsar uno abre esa misma tarjeta, reducida a su cifra.

### 14. Carpetas (`carpetas`)

Una carpeta es un grupo más, con número, nombre y edición propios, que otros señalan como la que los contiene. Por eso no hace falta nada nuevo para verla, compararla o limpiarla: todo eso trabaja con sus archivos, que son solo los de su raíz.

Contener y estar al lado son datos distintos. La jerarquía dice quién está dentro de quién, y el orden puesto a mano, dónde se ve cada uno; el panel junta los bloques de los que coinciden en las dos cosas. Todo grupo que se reúne o se mueve queda registrado como editado, así que conserva su número y sus miembros en los análisis siguientes.

#### En el disco (`disco`)

El disco se deduce de la jerarquía: tras cada cambio se calcula dónde debería estar cada archivo y se mueve solo lo que no lo esté. No hay una orden distinta para renombrar, meter o sacar, y si algo falla, el siguiente cambio lo vuelve a intentar.

De cada archivo se guarda el primer sitio que tuvo, y ahí vuelve. Se mueve por lotes: antes se anota el traslado, luego se enlaza y se desvincula como en la cuarentena, y al final cambia a la vez todo lo que nombra al archivo por su ruta. Si se corta a medias, al volver a abrir el dataset se mira en qué quedó cada uno.

Solo se quitan las carpetas que creó Tamiz, y si están vacías. Una carpeta que ya existía con ese nombre se aprovecha; un enlace no, porque el índice no los sigue y los archivos desaparecerían de Tamiz.

### 15. Circuito (`circuito`)

El análisis son cinco etapas (indexar, buscar, rescatar, agrupar y evaluar) y cada una lee del índice lo que dejó la anterior. `tamiz analizar` las encadena; la web puede ejecutarlas de una en una y da el mismo resultado.

Nadie apunta que algo está pendiente. Cada etapa guarda al terminar lo que tuvo delante: un sello con los ajustes que influyen en ella y la versión de su entrada, y los contenidos que abarcó. Si está al día se deduce al mirar, comparándolo con lo que hay, así que da igual si el cambio vino de la revisión, de la línea de órdenes o de alguien que copió un archivo. La versión de una etapa es un resumen de su resultado: si al repetirla sale lo mismo, las siguientes siguen valiendo.

Una etapa solo se ejecuta con las anteriores al día. Los procesos que parten de la revisión no esperan a nadie. Un índice hecho antes de que se guardaran las etapas se da por bueno; como no conserva los datos intermedios, la primera vez que haga falta algo se repite desde la búsqueda, que no abre archivos.

El cerrojo que frena los cambios de la revisión solo se toma al guardar. Solo trabaja un proceso a la vez, y para detenerlo se corta en el siguiente aviso de avance, que siempre cae entre dos pasos ya guardados.

El servidor responde a la misma petición con una línea JSON por cada paso. Si la página se recarga a medias, el proceso sigue y la nueva pregunta por dónde va.

## Parte neuronal (`semantica`)

Es opcional y nunca decide sola.

- **Rescate**: SSCD, una red entrenada para detectar copias, propone parejas. La geometría localiza la zona común, se recalculan las huellas dentro de ella y la pareja entra solo si el tiempo se alinea.
- **Atraer**: afinidad con los tres ejemplos más cercanos. El umbral sale de comparar cada ejemplo con los demás, así que un ejemplo raro no lo arruina.
- **Clasificar**: reglas en cascada con CLIP.
- **Lo que aparece**: el criterio de `parecidos` que compara significados, también con CLIP.

## Exportación sin fugas

Lo que comparte contenido forma una **familia** y cae siempre en la misma partición, incluidos los compilados con sus fuentes. El reparto depende del contenido y no del azar: no cambia al reordenar archivos. Si llega un archivo nuevo que conecta dos familias, una de ellas puede cambiar de partición.

## Ideas pendientes

- Descubrir solas las intros y pantallas finales por su repetición entre grupos sin relación.
- Comparar el audio, para separar doblajes y reforzar la alineación en planos fijos.
- Descripciones automáticas de cada archivo en el manifiesto.
