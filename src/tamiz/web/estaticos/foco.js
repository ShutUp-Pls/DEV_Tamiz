/* El archivo que se está mirando: uno solo y el mismo en las tres secciones. Con las flechas se pasa a otro,
   con Enter se abre fuera, y los televisores enseñan siempre la página en la que está. */

import { $, hayDialogo } from "./comun.js";
import { estaOculto } from "./ojo.js";
import { enPanel, extenderHasta, reanclar, ultimoElegido } from "./seleccion.js";
import { acercarTarjeta, columnas } from "./tarjetas.js";
import { alEncender, mostrarEnTelevisores } from "./televisores.js";

let sitio = null;
let actual = null;
let enPantalla = [];

/* Con `mantener` es el mismo sitio tras un cambio: sigue el que se miraba, si aún está. */
export function situarFoco(nuevo, mantener) {
  sitio = nuevo;
  actual = (mantener && sitio?.archivos.find((a) => a.id === actual?.id)) || (sitio?.archivos[0] ?? null);
}

export function ver(archivo) {
  actual = archivo;
  if (actual) mostrarEnTelevisores(actual);
  senalar();
}

/* Tras poner o rehacer una sección, que aún no sabe cuál es. */
export const refrescarFoco = () => ver(actual);

/* Así Enter abre el archivo y no vuelve a pulsar el último botón que se usó. */
export const enfocarActual = () => { if (actual) acercarTarjeta(actual, true); };

alEncender((archivos) => {
  enPantalla = archivos;
  // Al pasar de página se mira uno de los que han salido.
  if (actual && !estaOculto(actual) && archivos.length && !archivos.includes(actual)) [actual] = archivos;
  senalar();
});

function senalar() {
  for (const nodo of document.querySelectorAll("[data-actual], [data-en-pantalla]")) {
    delete nodo.dataset.actual;
    delete nodo.dataset.enPantalla;
  }
  const poner = (archivo, marca) => {
    for (const nodo of document.querySelectorAll(`#vista [data-refleja="${archivo.id}"]`)) nodo.dataset[marca] = "si";
  };
  for (const archivo of enPantalla) poner(archivo, "enPantalla");
  if (actual) poner(actual, "actual");
}

/* Tal como se ven las tarjetas, sin dar la vuelta al llegar a un borde. Sin ellas, uno tras otro. */
function vecino(tecla, desde) {
  const { archivos } = sitio;
  const porFila = columnas() || 1;
  const paso = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -porFila, ArrowDown: porFila }[tecla];
  if (!paso) return null;
  const i = archivos.indexOf(desde);
  const ultimo = archivos.length - 1;
  // La última fila puede estar a medias: desde encima de un hueco se baja a la última tarjeta.
  const hayFilaDebajo = Math.floor(i / porFila) < Math.floor(ultimo / porFila);
  if (tecla === "ArrowDown" && hayFilaDebajo) return archivos[Math.min(i + paso, ultimo)];
  return archivos[i + paso] ?? desde;
}

document.addEventListener("keydown", (e) => {
  if (!actual || e.ctrlKey || e.altKey || e.metaKey || document.body.dataset.arrastrando || hayDialogo()) return;
  // Donde las flechas ya sirven para algo, se quedan.
  if (e.target.closest?.("select, input:not([type=checkbox]), [role=slider], #calculo, #menu")) return;
  if (e.key === "Enter") {
    if (e.repeat || e.shiftKey || enPanel() || e.target.closest?.("button")) return;
    e.preventDefault();
    sitio.acciones.abrirFuera(actual);
    return;
  }
  // Sin tarjetas, ampliar la selección es cosa de la lista que se vea.
  if (e.shiftKey && (enPanel() || !columnas())) return;
  // Con Mayús se sigue desde el último elegido, aunque el ratón haya enseñado otro mientras tanto.
  const extremo = e.shiftKey && sitio.archivos.find((a) => a.id === ultimoElegido());
  const destino = vecino(e.key, extremo || actual);
  if (!destino) return;
  e.preventDefault();
  if (e.shiftKey) extenderHasta(destino, sitio.archivos, extremo || actual);
  else reanclar(destino);
  $("calculo").hidePopover();
  ver(destino);
  acercarTarjeta(destino, true);
});
