/* Selección de varios archivos, como en el escritorio: clic para elegir uno, Ctrl para sumar o quitar,
   Mayús para llegar hasta otro, con un clic o con las flechas, y arrastrar desde un hueco para rodear
   varios.

   Se eligen archivos y no nodos: un video queda elegido a la vez en su televisor y en su pista. Lo elegido
   se arrastra junto, y la ✕ de cualquiera vale para todos. */

import { $, crear, hayDialogo } from "./comun.js";

const UMBRAL_PX = 5;
const BORDE_PX = 36;
const PASO_PX = 14;
/* Lo que ya responde a que se pulse o se arrastre: ahí no empieza un recuadro. */
const OCUPADO = "[data-elegible], [data-agrupable], button, label, select, input, #zona, .mandos, .horizonte, .borde";

const elegidos = new Map();
/* Un tramo va del ancla al extremo: las flechas mueven el extremo. */
let ancla = null;
let extremo = null;
let alCambiar = () => {};
/* El panel izquierdo tiene su propia selección: las teclas son para donde se pulsó por última vez. */
let panel = false;
document.addEventListener("pointerdown", (e) => { panel = Boolean(e.target.closest?.("aside")); }, true);
document.addEventListener("keyup", (e) => {
  if (e.key === "Tab") panel = Boolean(document.activeElement?.closest("aside"));
});
export const enPanel = () => panel;

/* `todos()` da los archivos del grupo abierto; `enLista()`, los que se ven uno debajo de otro, en ese
   orden, y `alExtender(archivo)` pone uno de ellos a la vista. `aviso(cuantos)` se llama con cada cambio.
   Las flechas en la rejilla de imágenes son cosa del visor, que sabe cuántas columnas hay. */
export function iniciarSeleccion({ todos, enLista, alExtender, aviso }) {
  alCambiar = aviso;
  document.addEventListener("keydown", (e) => {
    if (panel || e.target.closest?.("input:not([type=checkbox]), select, textarea") || document.body.dataset.arrastrando
      || hayDialogo()) return;
    if (e.key === "Escape" && elegidos.size && !document.querySelector(":popover-open:not([popover=manual])")) vaciar();
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "a" && todos().length) {
      e.preventDefault();
      elegir(todos());
    }
    const paso = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[e.key];
    const orden = paso && e.shiftKey && !suma(e) && !e.altKey && !e.defaultPrevented ? enLista() : [];
    if (!orden.length) return;
    e.preventDefault();
    const lugar = orden.findIndex((a) => a.id === extremo);
    // Sin ninguno elegido se empieza por el primero.
    const destino = orden[lugar < 0 ? 0 : Math.max(0, Math.min(lugar + paso, orden.length - 1))];
    extenderHasta(destino, orden, destino);
    alExtender(destino);
  });
}

export const ultimoElegido = () => extremo;

/* Las flechas solas no eligen nada, pero dejan dicho desde dónde seguirán con Mayús. */
export function reanclar(archivo) {
  panel = false;
  ancla = extremo = archivo.id;
}

/* Elige del ancla a ese. Si no hay ancla entre los que se ven, lo es `desde`. */
export function extenderHasta(archivo, orden, desde) {
  if (!orden.some((a) => a.id === ancla)) ancla = desde.id;
  elegirTramo(archivo, orden);
}

function elegirTramo(archivo, orden, ademas = []) {
  extremo = archivo.id;
  const [desde, hasta] = [ancla, extremo].map((id) => orden.findIndex((a) => a.id === id)).sort((a, b) => a - b);
  elegir([...ademas, ...orden.slice(desde, hasta + 1)]);
}

export const suma = (e) => e.ctrlKey || e.metaKey;
export const estaElegido = (archivo) => elegidos.has(archivo.id);
export const cuantosElegidos = () => elegidos.size;
export const losElegidos = () => [...elegidos.values()];

function elegir(archivos) {
  elegidos.clear();
  for (const a of archivos) elegidos.set(a.id, a);
  pintar();
}

export function vaciar() {
  ancla = extremo = null;
  elegir([]);
}

export function elegirSolo(archivo) {
  reanclar(archivo);
  elegir([archivo]);
}

/* Tras recargar el grupo: siguen los que aún están. */
export function conservarElegidos(archivos) {
  elegir(archivos.filter(estaElegido));
}

function pintar() {
  for (const nodo of document.querySelectorAll("[data-elegible]")) senalar(nodo);
  alCambiar(elegidos.size);
}

function senalar(nodo) {
  if (elegidos.has(Number(nodo.dataset.elegible))) nodo.dataset.elegido = "si";
  else delete nodo.dataset.elegido;
}

export function elegible(nodo, archivo) {
  nodo.dataset.elegible = archivo.id;
  senalar(nodo);
  // Con Mayús, el navegador seleccionaría el texto que hay entre los dos clics.
  nodo.addEventListener("mousedown", (e) => { if (e.shiftKey) e.preventDefault(); });
  return nodo;
}

/* `orden` son los archivos tal como se ven donde se ha pulsado: el tramo de Mayús depende de él. */
export function pulsar(archivo, e, orden) {
  if (e.shiftKey && orden.some((a) => a.id === ancla)) {
    elegirTramo(archivo, orden, suma(e) ? [...elegidos.values()] : []);
    return;
  }
  reanclar(archivo);
  if (!suma(e)) elegir([archivo]);
  else elegir(estaElegido(archivo) ? [...elegidos.values()].filter((a) => a.id !== archivo.id)
    : [...elegidos.values(), archivo]);
}

/* Los que viajan al arrastrar uno: todos los elegidos, si es de ellos. Si no, pasa a serlo él. */
export function llevarse(archivo, e, orden) {
  if (!estaElegido(archivo)) {
    if (suma(e)) pulsar(archivo, e, orden);
    else elegirSolo(archivo);
  }
  const lugar = new Map(orden.map((a, i) => [a.id, i]));
  return [...elegidos.values()].sort((a, b) => lugar.get(a.id) - lugar.get(b.id));
}

/* Lo que necesita `recuadro` para elegir archivos. `archivos()` da los que hay. */
export function deArchivos(archivos) {
  let previos = [];
  return {
    nodos: "[data-elegible]",
    empezar(sumar) {
      previos = sumar ? [...elegidos.values()] : [];
      return previos.length > 0;
    },
    abarcar(nodos) {
      const tocados = new Set(nodos.map((nodo) => Number(nodo.dataset.elegible)));
      elegir([...previos, ...archivos().filter((a) => tocados.has(a.id))]);
    },
    vaciar,
  };
}

/* Rodear con el ratón desde cualquier hueco de `zona`. `interior` es la parte que se desplaza. De lo que se
   elige se ocupa quien llama: `nodos` es su selector, `empezar(sumar)` devuelve si hay algo que conservar
   y `abarcar(nodos)` recibe los que toca el recuadro. */
export function recuadro(zona, interior, eleccion) {
  zona.addEventListener("pointerdown", (inicio) => {
    if (inicio.button || inicio.target.closest(OCUPADO)) return;
    const caja = interior.getBoundingClientRect();
    // La barra de desplazamiento también es suya.
    if (inicio.target === interior && inicio.clientX - caja.left > interior.clientWidth) return;
    inicio.preventDefault();
    getSelection()?.removeAllRanges();
    document.activeElement?.blur?.();
    const oyentes = new AbortController();
    const conserva = eleccion.empezar(suma(inicio) || inicio.shiftKey);
    const dentro = inicio.clientY >= caja.top;
    const altura = interior.scrollTop;
    let marco = null;
    let punto = inicio;

    const acotar = (y) => Math.max(caja.top, Math.min(caja.bottom, y));
    /* Lo que se desplaza se mide en su propio sitio: el recuadro empezó en un punto que ya no se ve. */
    const vertical = (desplazable) => {
      const arranque = dentro ? inicio.clientY - (desplazable ? interior.scrollTop - altura : 0) : inicio.clientY;
      if (!desplazable) return [arranque, punto.clientY];
      return dentro ? [arranque, acotar(punto.clientY)] : [acotar(arranque), acotar(punto.clientY)];
    };
    const abarcar = () => {
      const [x0, x1] = [inicio.clientX, punto.clientX].sort((a, b) => a - b);
      eleccion.abarcar([...zona.querySelectorAll(eleccion.nodos)].filter((nodo) => {
        const c = nodo.getBoundingClientRect();
        const [y0, y1] = vertical(interior.contains(nodo)).sort((a, b) => a - b);
        return c.left < x1 && c.right > x0 && c.top < y1 && c.bottom > y0;
      }));
      const limites = zona.getBoundingClientRect();
      const [y0, y1] = vertical(dentro).sort((a, b) => a - b).map((y) => Math.max(limites.top, Math.min(limites.bottom, y)));
      Object.assign(marco.style, { left: `${x0}px`, top: `${y0}px`, width: `${x1 - x0}px`, height: `${y1 - y0}px` });
    };
    const desplazar = () => {
      if (!marco) return;
      const antes = interior.scrollTop;
      if (dentro && punto.clientY > caja.bottom - BORDE_PX) interior.scrollTop += PASO_PX;
      else if (dentro && punto.clientY < caja.top + BORDE_PX) interior.scrollTop -= PASO_PX;
      if (interior.scrollTop !== antes) abarcar();
      requestAnimationFrame(desplazar);
    };
    const terminar = () => {
      oyentes.abort();
      delete document.body.dataset.rodeando;
      if (!marco && !conserva) eleccion.vaciar();
      marco?.remove();
      marco = null;
    };
    const opciones = { signal: oyentes.signal };
    window.addEventListener("pointermove", (e) => {
      punto = e;
      if (!marco && Math.hypot(e.clientX - inicio.clientX, e.clientY - inicio.clientY) < UMBRAL_PX) return;
      if (!marco) {
        marco = crear("div", { id: "recuadro" });
        document.body.append(marco);
        document.body.dataset.rodeando = "si";
        requestAnimationFrame(desplazar);
      }
      abarcar();
    }, opciones);
    window.addEventListener("pointerup", terminar, opciones);
    window.addEventListener("pointercancel", terminar, opciones);
  });
}

export const anunciar = (cuantos) => {
  $("elegidos").textContent = cuantos > 1 ? `${cuantos} seleccionados: se arrastran y se marcan juntos` : "";
};
