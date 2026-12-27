/* Una tarea larga que no deja hacer nada más: tapa la página y dice por dónde va hasta que termina.

   Es un `dialog` modal del navegador, que ya deja todo lo de detrás fuera del alcance del ratón y
   del teclado. Los atajos de la página escuchan en el documento, así que se cortan aparte. */

import { $, ocultarGlobo } from "./comun.js";

let trabajando = false;

/* `tarea(avanzar)` hace el trabajo; `avanzar(parte, texto)` mueve la barra, de 0 a 1, o la deja girando
   si `parte` es null. Devuelve lo que devuelva la tarea. */
export async function bloquear(titulo, tarea) {
  ocultarGlobo();
  document.dispatchEvent(new Event("detener"));
  $("espera-titulo").textContent = titulo;
  $("espera-texto").textContent = "Preparando…";
  // Sin valor, la barra se mueve sola: aún no se sabe cuánto hay.
  $("espera-barra").removeAttribute("value");
  trabajando = true;
  $("espera").showModal();
  try {
    return await tarea((parte, texto) => {
      if (parte === null) $("espera-barra").removeAttribute("value");
      else $("espera-barra").value = parte;
      $("espera-texto").textContent = parte === null ? `${texto}…` : `${texto} · ${Math.floor(100 * parte)} %`;
    });
  } finally {
    trabajando = false;
    $("espera").close();
  }
}

/* Escape lo cerraría con el trabajo a medias. */
$("espera").addEventListener("cancel", (e) => { if (trabajando) e.preventDefault(); });
window.addEventListener("keydown", (e) => {
  if (!trabajando) return;
  e.stopImmediatePropagation();
  if (e.key === "Escape") e.preventDefault();
}, true);
