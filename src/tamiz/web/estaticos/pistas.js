/* La sección de pistas: todos los archivos del sitio sobre una línea de tiempo común, y las imágenes en el
   instante del que son. Es una barra de reproducción de las que se conectan a los televisores; sin ellos
   sigue sirviendo para recorrer la línea.

   En una caja cada pista empieza en cero: los archivos no tienen nada que ver entre sí. */

import { arrastrable } from "./arrastre.js";
import { botonCalculo } from "./calculo.js";
import { $, crear, describir, enLinea, nombreCorto } from "./comun.js";
import { botonFotograma } from "./fotograma.js";
import { botonOjo, reflejable } from "./ojo.js";
import { botonParecidos } from "./parecidos.js";
import { crearReloj } from "./reloj.js";
import { elegible } from "./seleccion.js";
import { insignias } from "./simbolos.js";
import { conectar, desconectar, procedencia } from "./televisores.js";
import { crearVentana, deslizador, enElArchivo, minutos, ritmo, situar, ubicar } from "./tiempo.js";

const MUCHAS = 200;
// Las demás cifras están en la tarjeta de cálculo.
const EN_LA_PISTA = ["duracion", "resolucion", "fps", "bitrate"];

let sitio = null;

const reloj = crearReloj(() => pintarCursor());
const barra = {
  reloj,
  situar: (archivo) => ({
    tramos: archivo.pista.tramos, coincide: hayComparacion() ? archivo.pista.coincide : null, instante: instanteDe(archivo),
  }),
};
const ventana = crearVentana({
  lienzo: $("linea"), marcas: $("marcas"), barra: $("desplazador-pistas"), zona: $("recorrido"),
  total: () => reloj.total || 1, posicion: () => reloj.posicion,
  alMover() {
    $("ajustar-pistas").hidden = ventana.entera();
    for (const marca of $("carriles").querySelectorAll(".instante")) orientar(marca);
  },
});

const esVideo = ({ tipo }) => tipo === "video";
const hayComparacion = () => sitio.clase === "grupo" && sitio.archivos.some(esVideo);
/* Sin videos con los que situarla, no tiene sentido decir que no se sabe. */
const instanteDe = ({ tipo, pista }) => (tipo === "video" || !hayComparacion() ? undefined
  : pista.alineada ? pista.tramos[0].inicio : null);

/* Con `mantener` es el mismo sitio tras un cambio: sigue el instante. */
export function abrirPistas(nuevo, mantener) {
  const vista = mantener && sitio && !ventana.entera() ? { ...ventana } : null;
  const altura = mantener ? $("recorrido").scrollTop : 0;
  sitio = nuevo;
  // Las pistas no cambian de orden: su número dice cuál es cuál en las tarjetas y en los televisores.
  const enOrden = sitio.archivos.toSorted((a, b) => a.numero - b.numero);
  $("carriles").classList.toggle("muchas", enOrden.length > MUCHAS);
  $("carriles").replaceChildren(...enOrden.map(carril));
  $("sin-pistas").hidden = enOrden.length > 0;
  $("recorrido").scrollTop = altura;
  $("leyenda-pistas").hidden = !hayComparacion();
  if (!mantener) reloj.parar();
  reloj.medir(Math.max(0, ...sitio.archivos.filter(esVideo).map((a) => a.pista.tramos.at(-1).fin)));
  $("pistas").classList.toggle("sin-tiempo", !reloj.total);
  $("zona").ariaValueMax = reloj.total.toFixed(1);
  ventana.enmarcar(vista?.origen ?? 0, vista?.largo ?? (reloj.total || 1));
  conectar(barra);
}

export function cerrarPistas() {
  desconectar(barra);
  reloj.detener();
  sitio = null;
  $("carriles").replaceChildren();
}

const nodoDe = ({ id }) => $("carriles").querySelector(`[data-refleja="${id}"]`);

/* Para llegar a una desde fuera. */
export const acercarPista = (archivo) => nodoDe(archivo)?.scrollIntoView({ block: "nearest" });

/* Solo ha cambiado lo que se dice de cada uno. */
export function refrescarPistas() {
  for (const a of sitio?.archivos ?? []) {
    const nodo = nodoDe(a);
    nodo.querySelector(".cifras").textContent = cifrasDe(a);
    nodo.querySelector(".insignias").replaceWith(insignias(a, sitio.acciones.irAUso));
  }
}

const cifrasDe = (a) => enLinea(a.cifras.filter((c) => EN_LA_PISTA.includes(c.clave)));

function rasgosDe(a) {
  const { pista, ruta } = a;
  const rasgos = [];
  const velocidad = esVideo(a) ? ritmo(pista.tramos[0]) : 1;
  if (Math.abs(velocidad - 1) > 0.02) rasgos.push(`va a ×${(1 / velocidad).toFixed(2)}`);
  if (pista.espejo) rasgos.push("espejo");
  if (!esVideo(a)) rasgos.push(procedencia(instanteDe(a)));
  else if (!pista.alineada && hayComparacion()) rasgos.push("sin alinear");
  rasgos.push(ruta.slice(0, Math.max(0, ruta.lastIndexOf("/"))));
  return rasgos.filter(Boolean).join(" · ");
}

function carril(a) {
  const { acciones, clase } = sitio;
  const { ruta, pista } = a;
  const rasgos = rasgosDe(a);
  const cabeza = crear("div", { className: "cabeza" }, ...(clase === "caja" ? [] : [botonOjo(a, acciones.mirar)]),
    crear("span", { className: "nombre" }, `${a.numero} · ${nombreCorto(ruta)} `, crear("small", { textContent: rasgos })),
    crear("div", { className: "lado" },
      crear("div", { className: "controles" },
        ...(esVideo(a) ? [botonFotograma(a, () => enElArchivo(pista.tramos, reloj.posicion))] : []),
        botonParecidos(a), botonCalculo(a)),
      insignias(a, acciones.irAUso)),
    crear("small", { className: "cifras", textContent: cifrasDe(a) }));
  cabeza.onpointerenter = () => {
    const medidas = clase === "caja" ? cifrasDe(a) : describir(a);
    cabeza.title = [ruta, rasgos, medidas, a.motivo].filter(Boolean).join("\n");
  };
  cabeza.onclick = (e) => { if (!e.target.closest("button")) acciones.ver(a); };
  arrastrable(cabeza, a, acciones.trasladar, {
    ...acciones.cambiarDeSitio, orden: () => sitio.archivos.toSorted((x, y) => x.numero - y.numero),
  });
  const clips = esVideo(a) ? pista.tramos.map((x) => ubicar(crear("div", { className: "clip" },
    ...pista.coincide.filter(([p, q]) => q > x.inicio && p < x.fin).map(([p, q]) => situar(
      crear("div", { className: "coincide" }),
      Math.max(p, x.inicio), Math.min(q, x.fin), x.inicio, x.fin - x.inicio))), x.inicio, x.fin)) : marcaDeInstante(a);
  const nodo = crear("div", { className: "carril" }, cabeza, crear("div", { className: "via" }, ...clips));
  return elegible(reflejable(nodo, a), a);
}

/* Dónde está la imagen en la línea. Al pulsarla se va a ese instante, para compararla con los videos. */
function marcaDeInstante(a) {
  const instante = instanteDe(a);
  if (typeof instante !== "number") return [];
  const marca = crear("button", {
    type: "button", className: "instante", title: `Ir a ${minutos(instante)}`,
    ariaLabel: `Ir al instante de ${a.ruta}, ${minutos(instante)}`, onclick: () => reloj.irA(instante),
  }, crear("img", { src: a.miniatura, alt: "", draggable: false, loading: "lazy" }));
  marca.dataset.instante = instante;
  return [ubicar(marca, instante, instante)];
}

/* Siempre hacia el lado donde hay más sitio, para que no se corte. */
function orientar(marca) {
  marca.classList.toggle("al-final", Number(marca.dataset.instante) > ventana.origen + ventana.largo / 2);
}

function pintarCursor() {
  const { posicion, total } = reloj;
  // La línea acercada sigue al cursor.
  if (total) ventana.asomar();
  ubicar($("cursor"), posicion, posicion);
  $("reloj").textContent = `${minutos(posicion)} / ${minutos(total)}`;
  $("zona").ariaValueNow = posicion.toFixed(1);
  $("zona").ariaValueText = minutos(posicion);
}

$("botones-pistas").append(...reloj.botones);
deslizador($("zona"), { total: () => reloj.total, posicion: () => reloj.posicion, irA: reloj.irA, ventana: () => ventana });
$("ajustar-pistas").onclick = () => ventana.enmarcar(0, reloj.total);
