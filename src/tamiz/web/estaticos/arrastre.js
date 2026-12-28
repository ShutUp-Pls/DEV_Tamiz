/* Arrastrar hasta un grupo del panel izquierdo, o sobre otro archivo para cambiarlo de sitio.

   Con eventos de puntero y no con los de arrastre del navegador: así un clic corto sigue
   siendo un clic y el video no se detiene. */

import { $, crear } from "./comun.js";
import { llevarse, pulsar } from "./seleccion.js";

const UMBRAL_PX = 6;
const BORDE_PX = 44;
const PASO_PX = 12;

/* En un grupo cabe de todo; en las salas y en casi todas las cajas, un solo tipo. Al abierto solo puede ir
   lo que aún no está en él. */
const grupoBajo = (nodo, tipos, alAbierto) => {
  const grupo = nodo?.closest("[data-destino]");
  const admite = grupo && (alAbierto || !grupo.dataset.abierto)
    && (!grupo.dataset.admite || tipos.every((tipo) => tipo === grupo.dataset.admite));
  return admite ? grupo : null;
};

/* Lo que se ve viajar con el ratón, con los `tipos` de lo que lleva. `terminar(soltado)` devuelve dónde ha
   caído, si vale. `buscar(debajo)` dice qué nodo lo recibiría y `modo(nodo, punto)`, de qué manera. */
export function iniciarViaje({
  imagen, texto, tipos, alAbierto = false, vecino = () => null,
  buscar = (debajo) => grupoBajo(debajo, tipos, alAbierto) ?? vecino(debajo), modo = () => "destino",
}) {
  let destino = null;
  let punto = null;
  let fantasma = crear("div", { id: "fantasma" }, ...(imagen ? [crear("img", { src: imagen, alt: "" })] : []), texto);
  document.body.dataset.arrastrando = tipos.join(" ");
  getSelection()?.removeAllRanges();
  document.body.append(fantasma);

  const senalar = (nuevo) => {
    if (destino && nuevo !== destino) delete destino.dataset.arrastre;
    destino = nuevo;
    if (destino) destino.dataset.arrastre = modo(destino, punto);
  };
  const seguir = (e) => {
    punto = e;
    fantasma.style.translate = `${e.clientX + 12}px ${e.clientY + 12}px`;
    senalar(buscar(document.elementFromPoint(e.clientX, e.clientY)));
  };
  // Cerca del borde de la lista o de las tarjetas, se desplazan solas para llegar a lo que no se ve.
  const desplazar = () => {
    if (!fantasma) return;
    for (const zona of punto ? [$("fijados"), $("lista"), $("resultados"), $("tarjetas"), $("montajes")] : []) {
      const caja = zona.getBoundingClientRect();
      if (punto.clientX >= caja.right || punto.clientX <= caja.left) continue;
      if (punto.clientY >= caja.bottom || punto.clientY <= caja.top) continue;
      if (punto.clientY > caja.bottom - BORDE_PX) zona.scrollTop += PASO_PX;
      else if (punto.clientY < caja.top + BORDE_PX) zona.scrollTop -= PASO_PX;
      seguir(punto);
    }
    requestAnimationFrame(desplazar);
  };
  requestAnimationFrame(desplazar);
  return {
    seguir,
    terminar(soltado) {
      const elegido = soltado ? destino : null;
      senalar(null);
      fantasma.remove();
      fantasma = null;
      delete document.body.dataset.arrastrando;
      return elegido;
    },
  };
}

/* Sigue el puntero desde que se pulsa hasta que se suelta, dentro o fuera del nodo. `mover` empieza a
   llamarse al pasar del umbral; `soltar(e, movido, cancelado)`, una vez. */
export function seguirPuntero(inicio, { mover, soltar, umbral = UMBRAL_PX }) {
  const oyentes = new AbortController();
  const opciones = { signal: oyentes.signal };
  let movido = false;
  const acabar = (e, cancelado) => {
    oyentes.abort();
    soltar(e, movido, cancelado);
  };
  window.addEventListener("pointermove", (e) => {
    movido ||= Math.hypot(e.clientX - inicio.clientX, e.clientY - inicio.clientY) >= umbral;
    if (movido) mover(e);
  }, opciones);
  window.addEventListener("pointerup", (e) => acabar(e, false), opciones);
  window.addEventListener("pointercancel", (e) => acabar(e, true), opciones);
}

const callar = (e) => e.stopPropagation();

/* El navegador da un arrastre también por un clic, y nadie ha pulsado nada. */
export function callarClic() {
  window.addEventListener("click", callar, true);
  setTimeout(() => window.removeEventListener("click", callar, true));
}

/* `trasladar(archivos, destino)` recibe el grupo donde se sueltan. `vecino(nodo, ids)` puede ofrecer
   otro destino bajo el cursor, y `intercambiar(vecino, ids)` lo atiende. Con `orden()`, los archivos
   tal como se ven, además se puede elegir con el ratón: entonces viajan todos los elegidos. */
export function arrastrable(nodo, archivo, trasladar, { orden, vecino = () => null, intercambiar } = {}) {
  nodo.addEventListener("pointerdown", (inicio) => {
    if (inicio.button || inicio.target.closest("button, label")) return;
    // Sobre algo ampliado, arrastrar es recorrerlo. Para llevárselo queda el resto de su marco.
    const ampliado = inicio.target.closest("[data-ampliado] .pantalla") !== null;
    let viaje = null;
    let archivos = [archivo];
    let ids = [];
    seguirPuntero(inicio, {
      mover(e) {
        if (ampliado) return;
        if (!viaje) {
          nodo.setPointerCapture(inicio.pointerId);
          nodo.dataset.arrastre = "origen";
          if (orden) archivos = llevarse(archivo, inicio, orden());
          ids = archivos.map((a) => a.id);
          viaje = iniciarViaje({
            imagen: archivo.miniatura, tipos: [...new Set(archivos.map((a) => a.tipo))],
            vecino: (debajo) => vecino(debajo, ids),
            texto: archivos.length > 1 ? `${archivos.length} archivos` : archivo.ruta.split("/").at(-1),
          });
        }
        viaje.seguir(e);
      },
      soltar(e, movido, cancelado) {
        if (!movido) {
          if (orden && !cancelado) pulsar(archivo, e, orden());
          return;
        }
        if (ampliado) return;
        callarClic();
        delete nodo.dataset.arrastre;
        const elegido = viaje.terminar(!cancelado);
        if (elegido?.dataset.destino) trasladar(archivos, elegido.dataset.destino);
        else if (elegido) intercambiar(elegido, ids);
      },
    });
  });
}
