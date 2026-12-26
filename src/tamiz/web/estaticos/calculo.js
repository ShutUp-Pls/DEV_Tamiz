/* Tarjeta flotante con el cálculo de un archivo: primero el cuadro para decidir de un vistazo y
   después las explicaciones. El servidor manda el texto y los colores; aquí se colocan.

   Los extremos de cada rango llevan a la tarjeta de quien los tiene, y una flecha, de vuelta al archivo
   desde el que se empezó: así se compara uno con los demás sin buscarlos.

   Es un popover del navegador: se cierra solo al pulsar fuera. */

import { $, avisar, crear, ocultarGlobo, pedir, valor } from "./comun.js";

const MARGEN = 8;

let deQuien = null;
/* El archivo cuya tarjeta se abrió con su botón: { id, ruta }. */
let partida = null;
let ensenar = () => {};

/* `alSaltar(id)` elige el archivo en el grupo que se está viendo. */
export function iniciarCalculo(alSaltar) {
  ensenar = alSaltar;
}

export function botonCalculo(archivo) {
  const boton = crear("button", {
    type: "button", className: "info", textContent: "!", title: "Cómo se ha calculado",
    ariaLabel: `Cómo se ha calculado ${archivo.ruta}`, ariaExpanded: "false",
  });
  boton.dataset.calculo = archivo.id;
  // Pulsar fuera ya cierra la tarjeta; sin esto, el mismo clic la volvería a abrir.
  let estabaAbierta = false;
  boton.onpointerdown = () => { estabaAbierta = deQuien === archivo.id; };
  boton.onclick = async (e) => {
    e.stopPropagation();
    if (estabaAbierta) {
      estabaAbierta = false;
      $("calculo").hidePopover();
      return;
    }
    const calculo = await cargar(archivo.id);
    if (!calculo) return;
    partida = { id: archivo.id, ruta: archivo.ruta };
    mostrar(calculo);
    situar(boton);
  };
  return boton;
}

async function cargar(id) {
  try {
    return await pedir(`/api/archivos/${id}/calculo`);
  } catch {
    avisar("No se pudo cargar el cálculo.");
    return null;
  }
}

/* La tarjeta cambia de archivo sin moverse: el mismo extremo sigue bajo el ratón. */
async function saltar(id) {
  const calculo = await cargar(id);
  if (!calculo || !$("calculo").matches(":popover-open")) return;
  mostrar(calculo);
  acomodar(parseFloat($("calculo").style.top));
  ensenar(id);
  // El botón pulsado ya no existe: quien use el teclado sigue por la flecha, o por donde se cierra.
  $("calculo").querySelector("header button").focus({ preventScroll: true });
}

function mostrar({ id, ruta, sugerido, frente, avisos, cuadro, apartados }) {
  const cerrar = crear("button", { type: "button", className: "cerrar", textContent: "✕", ariaLabel: "Cerrar" });
  cerrar.onclick = () => $("calculo").hidePopover();
  $("calculo").replaceChildren(
    crear("header", {}, ...(id === partida.id ? [] : [flecha()]),
      crear("h3", { textContent: ruta, title: ruta }), cerrar),
    comparacion(cuadro, sugerido, frente),
    ...avisos.map((texto) => crear("p", { className: "pendiente", textContent: texto })),
    ...apartados.map(apartado),
  );
  $("calculo").showPopover();
  $("calculo").scrollTop = 0;
  deQuien = id;
  senalarBotones();
}

function flecha() {
  const texto = `Volver a ${partida.ruta}`;
  return crear("button", {
    type: "button", className: "volver", textContent: "←", title: texto, ariaLabel: texto,
    onclick: () => saltar(partida.id),
  });
}

/* Un video tiene dos botones, en su pista y en su televisor: los dos dicen de quién es la tarjeta. */
function senalarBotones() {
  for (const boton of document.querySelectorAll(".info[data-calculo]")) {
    boton.ariaExpanded = String(Number(boton.dataset.calculo) === deQuien);
  }
}

/* Bajo cada cifra, la menor y la mayor del grupo, también con su color. */
function comparacion(cuadro, sugerido, frente) {
  // Donde no se compite no hay sugerencia: solo sus medidas.
  const titulo = sugerido === null ? [crear("span", { className: "leyenda", textContent: "Sin comparar" })] : [
    crear("span", { className: "leyenda" }, `${frente}:`,
      crear("b", { className: "mayor", textContent: "mayor" }),
      crear("b", { className: "menor", textContent: "menor" }),
      crear("b", { className: "especial", textContent: "caso especial" })),
    crear("span", { textContent: sugerido ? "conviene conservarlo" : "se puede descartar" })];
  return crear("section", { className: "comparacion" },
    crear("h4", {}, ...titulo),
    crear("dl", {}, ...cuadro.map((c) => crear("div", {},
      crear("dt", { textContent: c.nombre }), crear("dd", {}, valor(c)),
      crear("dd", { className: "rango" }, ...rango(c.rango))))));
}

function rango(extremos) {
  if (!extremos.length) return [];
  if (extremos.length === 1) return ["sin diferencias"];
  return extremos.flatMap((extremo, i) => [...(i ? [" – "] : []), enlace(extremo, i ? "mayor" : "menor")]);
}

/* Si lo tiene el propio archivo, o alguno que ya no está en el grupo, no hay a dónde ir. */
function enlace([texto, marca, id], cual) {
  if (id == null) return tenir([[texto, marca]])[0];
  const accion = `Ver la tarjeta del que tiene el valor ${cual}`;
  return crear("button", {
    type: "button", className: `extremo ${marca ?? ""}`, textContent: texto, title: accion,
    ariaLabel: `${texto}. ${accion}`, onclick: () => saltar(id),
  });
}

/* El servidor parte cada texto en trozos con su color, o sin él. */
const tenir = (trozos) => trozos.map(([texto, marca]) => (
  marca ? crear("b", { className: marca, textContent: texto }) : texto));

function apartado({ titulo, resultado, lineas, tabla }) {
  return crear("section", {},
    crear("h4", {}, titulo, crear("span", {}, ...tenir(resultado))),
    ...lineas.map((trozos) => crear("p", {}, ...tenir(trozos))),
    ...(tabla.length ? [enTabla(tabla)] : []));
}

function enTabla([cabecera, ...filas]) {
  const fila = (celdas, tipo) => crear("tr", {}, ...celdas.map((x) => crear(tipo, {}, ...tenir(x))));
  return crear("table", {},
    crear("thead", {}, fila(cabecera, "th")), crear("tbody", {}, ...filas.map((f) => fila(f, "td"))));
}

/* Al lado del botón, donde quepa entera. */
function situar(boton) {
  const { offsetWidth: ancho, style } = $("calculo");
  const caja = boton.getBoundingClientRect();
  const aLaDerecha = caja.right + MARGEN + ancho <= innerWidth - MARGEN;
  const izquierda = aLaDerecha ? caja.right + MARGEN : caja.left - MARGEN - ancho;
  style.left = `${Math.max(MARGEN, izquierda)}px`;
  acomodar(caja.top);
}

function acomodar(arriba) {
  const { offsetHeight: alto, style } = $("calculo");
  style.top = `${Math.max(MARGEN, Math.min(arriba, innerHeight - alto - MARGEN))}px`;
}

$("calculo").addEventListener("toggle", (e) => {
  if (e.newState !== "closed") return;
  ocultarGlobo();
  deQuien = null;
  senalarBotones();
});
