/* ¿En qué otro grupo encajaría este archivo, y según qué? El menú son los criterios que sirven para él, y
   la respuesta, los grupos del panel izquierdo puestos en ese orden. No mueve ni marca nada. */

import { abrirMenu, avisar, intentar, pedir, pedirConAvance, utilidad } from "./comun.js";
import { bloquear } from "./espera.js";
import { criterioPuesto, mostrarParecidos } from "./panel.js";

/* Por debajo de esto, tapar la página para enseñar una barra sería un parpadeo. */
const PACIENCIA_MS = 400;
const SIN_IA = "Con el extra «ia» instalado se puede ordenar también por lo que aparece: personas, objetos y lugares.";

let turno = 0;

/* Con `texto`, el botón lo lleva escrito en lugar del dibujo. */
export function botonParecidos(archivo, texto = "") {
  const boton = utilidad(
    "parecidos", "¿Y si fuera de otro grupo? Ordena los grupos por lo que se parecen a este archivo",
    () => intentar(() => ofrecer(boton, archivo)),
  );
  if (texto) {
    boton.classList.add("escrita");
    boton.replaceChildren(texto);
    boton.ariaLabel = `${texto} por lo que se parecen a ${archivo.ruta}`;
  }
  return boton;
}

async function ofrecer(boton, archivo) {
  const { criterios, ia } = await pedir(`/api/archivos/${archivo.id}/criterios`);
  if (!boton.isConnected) return;
  if (!criterios.length) {
    avisar("No se ha podido leer este archivo: no hay con qué compararlo.");
    return;
  }
  abrirMenu(boton, criterios.map((c) => ({
    texto: c.nombre, detalle: c.detalle, elegida: criterioPuesto(archivo.id) === c.clave,
    alElegir: () => intentar(() => ordenar(archivo, c)),
  })), { titulo: "Ordenar los grupos según…", nota: ia ? "" : SIN_IA });
}

async function ordenar(archivo, criterio) {
  turno += 1;
  const mio = turno;
  let ultimo = null;
  let avanzar = () => {};
  const tarea = pedirConAvance(`/api/archivos/${archivo.id}/parecidos`, { criterio: criterio.clave }, (paso) => {
    ultimo = paso;
    avanzar(paso.parte, paso.texto);
  });
  const pronto = await Promise.race([tarea, new Promise((listo) => { setTimeout(listo, PACIENCIA_MS); })]);
  const { grupos } = pronto ?? await bloquear("Buscando los grupos que más se parecen", (mover) => {
    avanzar = mover;
    if (ultimo) avanzar(ultimo.parte, ultimo.texto);
    return tarea;
  });
  if (turno === mio) mostrarParecidos({ archivo, criterio, grupos });
}
