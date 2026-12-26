# Arquitectura

```
archivos ─ indexado ─▶ firmas ─ candidatos ─▶ parejas ─ alineacion ─▶ relaciones
                                                                          │
            veredictos ◀─ decision ◀─ calidad + geometria ◀─ agrupacion ◀─┘
                 │
     revisión web · operaciones (cuarentena) · exportacion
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

Las compilaciones se detectan aparte y no unen grupos. En los prototipos, una sola compilación fundía todas sus fuentes en un grupo.

### 5. Calidad (`calidad`, `geometria`)

Todo se mide contra una referencia del grupo y nunca entre contenidos distintos:

- **Detalle**: la menor escala a la que un fotograma se reduce y reconstruye sin pérdida. Delata los reescalados. La varianza del Laplaciano, habitual para esto, premia el ruido, los rótulos y el exceso de enfoque.
- **Rótulos**: bordes que están en una copia y no en la otra, atribuidos a la que los mantiene quietos.
- **Encuadre**: fracción de la escena visible, sin contar los fondos borrosos de relleno.
- **Fluidez**: fotogramas únicos por segundo, no los declarados.

### 6. Decisión (`decision`)

Se recorren las copias de mejor a peor. Una copia sobra solo si las ya conservadas cubren a la vez su tiempo, su encuadre y su calidad.

### 7. Operaciones (`operaciones`)

Mover es enlazar y luego desvincular, porque `rename` sobrescribe en silencio. Cada movimiento se anota antes de hacerse, y un lote interrumpido se resuelve en la siguiente ejecución. Antes de mover se comprueba que los archivos no cambiaron desde el análisis. Si descartas a mano una copia que respaldaba a otras, esas otras dejan de descartarse salvo que otra conservada las cubra.

## Parte neuronal (`semantica`)

Es opcional y nunca decide sola.

- **Rescate**: SSCD, una red entrenada para detectar copias, propone parejas. La geometría localiza la zona común, se recalculan las huellas dentro de ella y la pareja entra solo si el tiempo se alinea.
- **Atraer**: afinidad con los tres ejemplos más cercanos. El umbral sale de comparar cada ejemplo con los demás, así que un ejemplo raro no lo arruina.
- **Clasificar**: reglas en cascada con CLIP.

## Exportación sin fugas

Lo que comparte contenido forma una **familia** y cae siempre en la misma partición, incluidas las compilaciones con sus fuentes. El reparto depende del contenido y no del azar: no cambia al reordenar archivos. Si llega un archivo nuevo que conecta dos familias, una de ellas puede cambiar de partición.

## Ideas pendientes

- Unir dos grupos a mano desde la revisión web; hoy solo se puede separar.
- Descubrir solas las intros y pantallas finales por su repetición entre grupos sin relación.
- Comparar el audio, para separar doblajes y reforzar la alineación en planos fijos.
- Descripciones automáticas de cada archivo en el manifiesto.
