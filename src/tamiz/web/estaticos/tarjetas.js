/* La sección de tarjetas: una por archivo, con lo que se puede hacer con él. Los televisores enseñan el de
   la tarjeta que se pulsa o, si todo son imágenes, el de aquella por la que pasa el ratón: así se comparan
   de un vistazo. Con videos no, porque de camino a sus mandos se cambiaría a otro. */

import { arrastrable } from "./arrastre.js";
import { botonCalculo } from "./calculo.js";
import { $, alDobleClic, cifrasDeTarjeta, crear } from "./comun.js";
import { botonOjo, reflejable } from "./ojo.js";
import { botonParecidos } from "./parecidos.js";
import { elegible } from "./seleccion.js";
import { insignias } from "./simbolos.js";
import { minutos } from "./tiempo.js";

const MUCHAS = 200;

let sitio = null;
let soloImagenes = false;

export function abrirTarjetas(nuevo, mantener) {
  const altura = mantener ? $("tarjetas").scrollTop : 0;
  sitio = nuevo;
  const { archivos } = sitio;
  soloImagenes = archivos.every((a) => a.tipo === "imagen");
  $("rejilla").classList.toggle("muchas", archivos.length > MUCHAS);
  $("rejilla").replaceChildren(...archivos.map(tarjeta));
  $("sin-tarjetas").hidden = archivos.length > 0;
  $("tarjetas").scrollTop = altura;
}

export function cerrarTarjetas() {
  sitio = null;
  $("rejilla").replaceChildren();
}

const nodoDe = ({ id }) => $("rejilla").querySelector(`[data-refleja="${id}"]`);

/* Solo ha cambiado lo que se dice de cada uno. */
export function refrescarTarjetas() {
  for (const a of sitio?.archivos ?? []) {
    const nodo = nodoDe(a);
    nodo.querySelector(".cifras").textContent = cifrasDeTarjeta(a);
    nodo.querySelector(".motivo").textContent = a.motivo;
    nodo.querySelector(".insignias").replaceWith(insignias(a, sitio.acciones.irAUso));
  }
}

/* El orden de los archivos es otro. */
export function reordenarTarjetas() {
  if (!sitio) return;
  const altura = $("tarjetas").scrollTop;
  const nodos = new Map([...$("rejilla").children].map((nodo) => [Number(nodo.dataset.refleja), nodo]));
  $("rejilla").replaceChildren(...sitio.archivos.map((a) => nodos.get(a.id)));
  $("tarjetas").scrollTop = altura;
}

/* Cuántas hay por fila, o cero si no se ven las tarjetas. */
export const columnas = () => (sitio?.archivos.length
  ? getComputedStyle($("rejilla")).gridTemplateColumns.split(" ").length : 0);

export function acercarTarjeta(archivo, enfocar = false) {
  const nodo = nodoDe(archivo);
  if (enfocar) nodo?.focus({ preventScroll: true });
  nodo?.scrollIntoView({ block: "nearest" });
}

function tarjeta(a) {
  const { clase, acciones } = sitio;
  const nodo = reflejable(crear("article", { tabIndex: -1 },
    crear("img", { src: a.miniatura, alt: "", loading: "lazy", draggable: false }),
    insignias(a, acciones.irAUso),
    crear("div", { className: "controles" }, ...(clase === "caja" ? [] : [botonOjo(a, acciones.mirar)]), botonCalculo(a)),
    ...(a.tipo === "video" ? [crear("span", { className: "dura", textContent: `▶ ${minutos(a.duracion, 0)}` })] : []),
    botonParecidos(a, "Ordenar grupos"),
    crear("div", { className: "cuerpo" },
      crear("span", { className: "ruta", textContent: `${a.numero} · ${a.ruta}` }),
      crear("span", { className: "datos cifras", textContent: cifrasDeTarjeta(a) }),
      crear("span", { className: "datos motivo", textContent: a.motivo }))), a);
  nodo.title = `Doble clic o Enter para ${a.tipo === "video" ? "abrirlo en tu reproductor" : "abrirla en tu visor de imágenes"}`;
  alDobleClic(nodo, () => acciones.abrirFuera(a));
  arrastrable(nodo, a, acciones.trasladar, { ...acciones.cambiarDeSitio, orden: () => sitio.archivos });
  nodo.onclick = (e) => { if (!e.target.closest("button")) acciones.ver(a); };
  if (soloImagenes) {
    nodo.onpointerenter = (e) => { if (seHaMovido(e) && !document.body.dataset.rodeando) acciones.ver(a); };
  }
  return elegible(nodo, a);
}

/* Al desplazarse las tarjetas bajo un ratón quieto, el navegador avisa igual que si hubiera entrado en otra.
   Sin esto, los televisores saltarían solos al moverse con las flechas. */
let ultimo = { x: 0, y: 0 };
const seHaMovido = (e) => e.clientX !== ultimo.x || e.clientY !== ultimo.y;
document.addEventListener("pointermove", (e) => { ultimo = { x: e.clientX, y: e.clientY }; });
