/* Arrastrar un archivo hasta un grupo del panel izquierdo, o sobre otro para cambiarlos de sitio.

   Con eventos de puntero y no con los de arrastre del navegador: así un clic corto sigue
   siendo un clic y el video no se detiene. */

import { $, crear } from "./comun.js";

const UMBRAL_PX = 6;
const BORDE_PX = 44;
const PASO_PX = 12;

/* Un compilado es un video: se pasa de una categoría a la otra arrastrándolo. */
const grupoBajo = (nodo, archivo) => {
  const grupo = nodo?.closest("[data-destino]");
  const admite = grupo && !grupo.dataset.abierto
    && (!grupo.dataset.tipo || (grupo.dataset.tipo === "imagen") === (archivo.tipo === "imagen"));
  return admite ? grupo : null;
};

/* `trasladar(archivo, destino)` recibe el grupo donde se suelta. `vecino(nodo)` puede ofrecer
   otro destino bajo el cursor, y `intercambiar(vecino)` lo atiende. */
export function arrastrable(nodo, archivo, trasladar, { vecino = () => null, intercambiar } = {}) {
  nodo.addEventListener("pointerdown", (inicio) => {
    if (inicio.button || inicio.target.closest("button, label")) return;
    const oyentes = new AbortController();
    const opciones = { signal: oyentes.signal };
    let fantasma = null;
    let destino = null;
    let punto = inicio;

    const senalar = (nuevo) => {
      if (nuevo === destino) return;
      if (destino) delete destino.dataset.arrastre;
      destino = nuevo;
      if (destino) destino.dataset.arrastre = "destino";
    };
    const seguir = () => {
      fantasma.style.translate = `${punto.clientX + 12}px ${punto.clientY + 12}px`;
      const debajo = document.elementFromPoint(punto.clientX, punto.clientY);
      senalar(grupoBajo(debajo, archivo) ?? vecino(debajo));
    };
    // Cerca del borde de la lista o de las tarjetas, se desplazan solas para llegar a lo que no se ve.
    const desplazar = () => {
      if (!fantasma) return;
      for (const zona of [$("fijados"), $("lista"), $("tarjetas"), $("montajes")]) {
        const caja = zona.getBoundingClientRect();
        if (punto.clientX >= caja.right || punto.clientX <= caja.left) continue;
        if (punto.clientY >= caja.bottom || punto.clientY <= caja.top) continue;
        if (punto.clientY > caja.bottom - BORDE_PX) zona.scrollTop += PASO_PX;
        else if (punto.clientY < caja.top + BORDE_PX) zona.scrollTop -= PASO_PX;
        seguir();
      }
      requestAnimationFrame(desplazar);
    };
    const empezar = () => {
      nodo.setPointerCapture(inicio.pointerId);
      nodo.dataset.arrastre = "origen";
      document.body.dataset.arrastrando = archivo.tipo;
      getSelection()?.removeAllRanges();
      fantasma = crear("div", { id: "fantasma" },
        crear("img", { src: archivo.miniatura, alt: "" }), archivo.ruta.split("/").at(-1));
      document.body.append(fantasma);
      requestAnimationFrame(desplazar);
    };
    const terminar = (soltado) => {
      oyentes.abort();
      if (!fantasma) return;
      fantasma.remove();
      fantasma = null;
      delete nodo.dataset.arrastre;
      delete document.body.dataset.arrastrando;
      const elegido = soltado ? destino : null;
      senalar(null);
      if (elegido?.dataset.destino) trasladar(archivo, elegido.dataset.destino);
      else if (elegido) intercambiar(elegido);
    };

    window.addEventListener("pointermove", (e) => {
      punto = e;
      const recorrido = Math.hypot(e.clientX - inicio.clientX, e.clientY - inicio.clientY);
      if (!fantasma && recorrido < UMBRAL_PX) return;
      if (!fantasma) empezar();
      seguir();
    }, opciones);
    window.addEventListener("pointerup", () => terminar(true), opciones);
    window.addEventListener("pointercancel", () => terminar(false), opciones);
  });
}
