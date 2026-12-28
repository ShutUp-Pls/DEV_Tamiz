/* Visor de imágenes, siempre a la vista junto a las tarjetas.

   El marco mide lo que la más ancha por lo que la más alta y no cambia en todo el grupo. Todas
   se dibujan a la misma escala, así que al pasar de una a otra se ve cuánto cambian el tamaño,
   la proporción y el encuadre. */

import { $, cifrasDeImagen, crear, hayDialogo } from "./comun.js";
import { crearLente } from "./lente.js";
import { crearLupa } from "./lupa.js";
import { estaOculto, reflejable } from "./ojo.js";
import { enPanel, extenderHasta, reanclar, ultimoElegido } from "./seleccion.js";
import { insignias } from "./simbolos.js";

const CARGAS_A_LA_VEZ = 3;
const PRECARGA_MAXIMA = 40;
const RECORRIDO_DE_RUEDA = 50;

let capas = [];
let vista = null;
let rueda = 0;
let acciones = {};
/* Se conserva al pasar de una imagen a otra: es como se compara un mismo detalle. */
const lupa = crearLupa($("marco"), "#escenario");
crearLente($("marco"), "#escenario", ".capa.visible:not([data-ojo=oculto]) > img:last-of-type");

/* `tarjetas` va en el mismo orden que `archivos`. Se ve una al pasar el ratón por su tarjeta, al
   llegar con las flechas o con la rueda. Si es el mismo grupo tras un cambio, sigue la que estaba.
   De las acciones usa `abrirFuera` e `irAUso`. */
export function abrirVisor(archivos, tarjetas, nuevasAcciones) {
  acciones = nuevasAcciones;
  const ancho = Math.max(...archivos.map((a) => a.ancho));
  const alto = Math.max(...archivos.map((a) => a.alto));
  $("doble").style.setProperty("--razon", ancho / alto);
  capas = archivos.map((a, i) => crearCapa(a, tarjetas[i], ancho, alto));
  for (const c of capas) {
    c.tarjeta.onclick = () => mostrar(c);
    c.tarjeta.onpointerenter = (e) => {
      if (seHaMovido(e) && !document.body.dataset.rodeando) mostrar(c);
    };
  }
  $("ampliable").replaceChildren();
  rueda = 0;
  if (!capas.some((c) => c.archivo.id === vista?.archivo.id)) lupa.restablecer();
  mostrar(capas.find((c) => c.archivo.id === vista?.archivo.id) ?? capas[0]);
  precargar(capas);
}

/* Así Enter abre la imagen y no vuelve a pulsar el último botón que se usó. */
export function enfocarTarjeta() {
  vista?.tarjeta.focus({ preventScroll: true });
}

/* Las tarjetas han cambiado de sitio: `archivos` trae el orden nuevo. */
export function reordenarVisor(archivos, elegido) {
  capas.sort((a, b) => archivos.indexOf(a.archivo) - archivos.indexOf(b.archivo));
  mostrar(capas.find((c) => c.archivo === elegido));
}

export function cerrarVisor() {
  capas = [];
  vista = null;
  lupa.restablecer();
  $("ampliable").replaceChildren();
}

/* El nodo se crea la primera vez que hace falta: en espera puede haber miles. */
function crearCapa(archivo, tarjeta, ancho, alto) {
  return { archivo, tarjeta, ancho, alto, nodo: null, carga: null, fallo: false };
}

function montar(capa) {
  if (capa.nodo) return;
  const { archivo, ancho, alto } = capa;
  // La miniatura queda debajo: si la original aún se está abriendo, nunca se ve un hueco.
  const nodo = reflejable(crear("div", { className: "capa" },
    crear("img", { src: archivo.miniatura, alt: "", draggable: false })), archivo);
  nodo.style.width = `${(100 * archivo.ancho) / ancho}%`;
  nodo.style.height = `${(100 * archivo.alto) / alto}%`;
  capa.nodo = nodo;
  $("ampliable").append(nodo);
}

function cargar(capa) {
  montar(capa);
  capa.carga ??= (async () => {
    const original = crear("img", { src: `/medio/${capa.archivo.id}`, alt: capa.archivo.ruta, draggable: false });
    try {
      await original.decode();
      capa.nodo.append(original);
    } catch {
      capa.fallo = true;
      if (vista === capa) rotular();
    }
  })();
  return capa.carga;
}

async function precargar(estas) {
  const cola = estas.slice(0, PRECARGA_MAXIMA);
  const obrero = async () => {
    // Si se abre otro grupo, se deja de pedir.
    while (cola.length && capas === estas) await cargar(cola.shift());
  };
  await Promise.all(Array.from({ length: CARGAS_A_LA_VEZ }, obrero));
}

function mostrar(capa) {
  vista?.nodo.classList.remove("visible");
  vista?.tarjeta.classList.remove("a-la-vista");
  vista = capa;
  cargar(capa);
  capa.nodo.classList.add("visible");
  capa.tarjeta.classList.add("a-la-vista");
  rotular();
}

/* Para llegar a una desde fuera de la rejilla. */
export function mostrarImagen(id) {
  const capa = capas.find((c) => c.archivo.id === id);
  if (!capa) return;
  mostrar(capa);
  capa.tarjeta.scrollIntoView({ block: "nearest" });
}

/* Ha cambiado lo que se dice de ella o su ojo, pero la imagen es la misma. */
export function refrescarVisor() {
  if (vista) rotular();
}

function rotular() {
  const { archivo, fallo } = vista;
  $("nombre").textContent = `${capas.indexOf(vista) + 1}/${capas.length} · ${archivo.ruta}`;
  $("nombre").title = archivo.ruta;
  $("simbolos").replaceChildren(insignias(archivo, acciones.irAUso));
  $("detalles").textContent = cifrasDeImagen(archivo)
    + (fallo ? " · el navegador no abre este formato: se muestra la miniatura" : "");
  $("sin-vista").hidden = !estaOculto(archivo);
}

$("marco").onwheel = (e) => {
  // Acercada, la rueda la recorre; de eso se encarga la lupa.
  if (e.defaultPrevented) return;
  e.preventDefault();
  if (!capas.length || lupa.enUso(e)) return;
  // Un panel táctil manda muchos pasos pequeños; una rueda, pocos y grandes.
  rueda += e.deltaMode ? Math.sign(e.deltaY) * RECORRIDO_DE_RUEDA : e.deltaY;
  if (Math.abs(rueda) < RECORRIDO_DE_RUEDA) return;
  // Las ocultas se saltan, salvo que lo estén todas.
  const visibles = capas.filter((c) => c === vista || !estaOculto(c.archivo));
  mostrar(visibles[(visibles.indexOf(vista) + Math.sign(rueda) + visibles.length) % visibles.length]);
  vista.tarjeta.scrollIntoView({ block: "nearest" });
  rueda = 0;
};

/* Al desplazarse las tarjetas bajo un ratón quieto, el navegador avisa igual que si hubiera
   entrado en otra. Sin esto, la vista previa saltaría sola al moverse con las flechas. */
let ultimo = { x: 0, y: 0 };
const seHaMovido = (e) => e.clientX !== ultimo.x || e.clientY !== ultimo.y;
document.addEventListener("pointermove", (e) => { ultimo = { x: e.clientX, y: e.clientY }; });

/* Las flechas recorren la rejilla tal como se ve, sin dar la vuelta al llegar a un borde. */
function vecina(tecla, desde) {
  const columnas = getComputedStyle($("rejilla")).gridTemplateColumns.split(" ").length;
  const paso = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -columnas, ArrowDown: columnas }[tecla];
  if (!paso) return null;
  const i = capas.indexOf(desde);
  const ultima = capas.length - 1;
  // La última fila puede estar a medias: desde encima de un hueco se baja a la última tarjeta.
  const hayFilaDebajo = Math.floor(i / columnas) < Math.floor(ultima / columnas);
  if (tecla === "ArrowDown" && hayFilaDebajo) return capas[Math.min(i + paso, ultima)];
  return capas[i + paso] ?? desde;
}

document.addEventListener("keydown", (e) => {
  if (!vista || e.ctrlKey || e.altKey || e.metaKey || document.body.dataset.arrastrando || hayDialogo()) return;
  // Donde las flechas ya sirven para algo, se quedan.
  if (e.target.closest?.("select, input:not([type=checkbox]), #calculo")) return;
  if (e.key === "Enter") {
    if (e.repeat || e.shiftKey || e.target.closest?.("button")) return;
    e.preventDefault();
    acciones.abrirFuera(vista.archivo);
    return;
  }
  if (e.shiftKey && enPanel()) return;
  // Con Mayús se sigue desde el último elegido, aunque el ratón haya enseñado otra mientras tanto.
  const extremo = e.shiftKey && capas.find((c) => c.archivo.id === ultimoElegido());
  const destino = vecina(e.key, extremo || vista);
  if (!destino) return;
  e.preventDefault();
  if (e.shiftKey) extenderHasta(destino.archivo, capas.map((c) => c.archivo), (extremo || vista).archivo);
  else reanclar(destino.archivo);
  $("calculo").hidePopover();
  mostrar(destino);
  enfocarTarjeta();
  destino.tarjeta.scrollIntoView({ block: "nearest" });
});
