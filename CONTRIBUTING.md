# Cómo contribuir

Para instalar el entorno y pasar las pruebas, mira [Desarrollo](README.md#desarrollo) en el README.

## Formato de los commits

Se usa [Conventional Commits](https://www.conventionalcommits.org/es/v1.0.0/):

```text
tipo(ámbito): descripción

Cuerpo opcional: qué problema había y por qué se resuelve así.

Pie opcional
```

Por ejemplo:

```text
feat(web): abrir archivos con doble clic
fix(web): evitar miniaturas de otro archivo
docs(readme): explicar cómo se restaura desde la papelera
```

### Tipo

| Tipo | Para qué |
|---|---|
| `feat` | Una función nueva o un cambio en lo que ve quien usa Tamiz |
| `fix` | Corregir un error |
| `perf` | Lo mismo, pero más rápido o con menos memoria |
| `refactor` | Reordenar código sin cambiar lo que hace |
| `docs` | Solo documentación |
| `test` | Solo pruebas |
| `style` | Solo formato del código |
| `build` | Dependencias y empaquetado |
| `chore` | Mantenimiento que no entra en los demás |

### Ámbito

Es la parte del proyecto que cambia, en minúsculas. Se omite si el cambio afecta a todo.

| Ámbito | Qué abarca |
|---|---|
| `web` | La revisión en el navegador y su servidor |
| `cli` | Los comandos y sus opciones |
| `indexado` | Lectura de archivos, huellas e índice |
| `analisis` | Búsqueda de copias, alineación, geometría y agrupación |
| `calidad` | Nota, detalle real, comparativa, sugerencias y su explicación |
| `grupos` | Edición y evaluación de grupos, pistas, compilados y clips |
| `operaciones` | Papelera, cuarentena y deshacer |
| `exportacion` | El manifiesto del dataset limpio |
| `semantica` | Lo que usa redes neuronales |
| `banco` | El banco de pruebas |

Los archivos sueltos usan su nombre: `docs(readme)`, `feat(suffle)`.

### Descripción

- En español y en infinitivo: «añadir», «corregir», «quitar».
- Empieza en minúscula y no lleva punto final.
- La primera línea entera no pasa de 72 caracteres.
- Dice qué cambia, no qué archivos se tocaron.

### Cuerpo y pie

El cuerpo va tras una línea en blanco y explica el porqué cuando no es evidente. El pie sirve para referencias (`Refs: #12`) y coautorías (`Co-Authored-By: …`).

### Cambios incompatibles

Si algo que funcionaba deja de hacerlo igual (una opción, un comando, el índice guardado), añade `!` antes de los dos puntos y explica en el pie qué hay que hacer:

```text
feat(cli)!: aplicar solo lo marcado

BREAKING CHANGE: `tamiz aplicar` ya no sigue las sugerencias. Marca antes
en `tamiz revisar` lo que quieras mover.
```

### Un commit, un cambio

Si la descripción necesita una «y», seguramente son dos commits. Las pruebas y la documentación de un cambio van en su mismo commit.

Antes de cada commit, `pytest` y `ruff check .` no deben dar errores nuevos.
