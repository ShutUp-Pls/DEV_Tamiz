/* Tarjeta flotante con las cifras de un archivo: primero el cuadro, para verlas de un vistazo, y después de
   dónde sale cada una. Con su símbolo se abre una sola. El servidor manda el texto y los colores; aquí se
   colocan.

   Los extremos de cada rango llevan a la tarjeta de quien los tiene, y una flecha, de vuelta al archivo
   desde el que se empezó: así se compara uno con los demás sin buscarlos.

   Es un popover del navegador: se cierra solo al pulsar fuera. */

import { $, avisar, crear, ocultarGlobo, pedir, simbolo, valor } from "./comun.js";
import { sinApartados } from "./ojo.js";

const MARGEN = 8;

let deQuien = null;
/* El archivo cuya tarjeta se abrió con uno de sus botones: { id, ruta }. */
let partida = null;
/* La única que se enseña, o null si están todas. */
let metrica = null;
let origen = delGrupo;
let ensenar = () => {};

/* De dónde salen los datos si no se dice otra cosa: del archivo entero, frente a su grupo. */
export function delGrupo(id) {
  return pedir(`/api/archivos/${id}/calculo${sinApartados()}`);
}

/* `alSaltar(id)` elige el archivo en el grupo que se está viendo. */
export function iniciarCalculo(alSaltar) {
  ensenar = alSaltar;
}

/* Reúne todas las cifras. `cargar(id)` da los datos, por si no son los del grupo. */
export function botonCalculo(archivo, cargar = delGrupo) {
  const boton = crear("button", {
    type: "button", className: "info", textContent: "!", title: "Todas sus cifras y de dónde salen",
    ariaLabel: `Todas las cifras de ${archivo.ruta}`,
  });
  return abridor(boton, archivo, null, cargar);
}

/* El símbolo de una cifra que destaca: abre solo esa. */
export function botonMetrica(archivo, { clave, nombre, texto, marca, nota }, cargar = delGrupo) {
  const boton = simbolo(clave, `${texto ? `${nombre}: ${texto}` : nombre} · ${nota}`, "button", nombre);
  boton.type = "button";
  boton.classList.add(marca);
  return abridor(boton, archivo, clave, cargar);
}

function abridor(boton, archivo, clave, cargar) {
  boton.dataset.calculo = archivo.id;
  boton.dataset.metrica = clave ?? "";
  boton.ariaExpanded = "false";
  // Pulsar fuera ya cierra la tarjeta; sin esto, el mismo clic la volvería a abrir.
  let estabaAbierta = false;
  boton.addEventListener("pointerdown", () => { estabaAbierta = boton.ariaExpanded === "true"; });
  boton.onclick = async (e) => {
    e.stopPropagation();
    ocultarGlobo();
    if (estabaAbierta) {
      estabaAbierta = false;
      $("calculo").hidePopover();
      return;
    }
    const calculo = await obtener(archivo.id, cargar);
    if (!calculo) return;
    partida = { id: archivo.id, ruta: archivo.ruta };
    [metrica, origen] = [clave, cargar];
    mostrar(calculo);
    situar(boton);
  };
  return boton;
}

async function obtener(id, cargar) {
  try {
    return await cargar(id);
  } catch {
    avisar("No se han podido cargar sus cifras.");
    return null;
  }
}

/* La tarjeta cambia de archivo sin moverse: el mismo extremo sigue bajo el ratón. */
async function saltar(id) {
  const calculo = await obtener(id, origen);
  if (!calculo || !$("calculo").matches(":popover-open")) return;
  mostrar(calculo);
  acomodar(parseFloat($("calculo").style.top));
  ensenar(id);
  // El botón pulsado ya no existe: quien use el teclado sigue por la flecha, o por donde se cierra.
  $("calculo").querySelector("header button").focus({ preventScroll: true });
}

function mostrar(calculo) {
  const { id, ruta, frente, avisos } = calculo;
  const elegidas = (partes) => partes.filter((x) => !metrica || x.clave === metrica);
  const [cuadro, apartados] = [elegidas(calculo.cuadro), elegidas(calculo.apartados)];
  const cerrar = crear("button", { type: "button", className: "cerrar", textContent: "✕", ariaLabel: "Cerrar" });
  cerrar.onclick = () => $("calculo").hidePopover();
  $("calculo").classList.toggle("una", metrica !== null);
  $("calculo").replaceChildren(
    crear("header", {}, ...(id === partida.id ? [] : [flecha()]),
      crear("h3", { textContent: ruta, title: ruta }), ...(metrica ? [botonDeTodas(calculo)] : []), cerrar),
    ...(cuadro.length ? [comparacion(cuadro, frente)] : []),
    ...avisos.map((texto) => crear("p", { className: "pendiente", textContent: texto })),
    ...apartados.map(apartado),
    // Al saltar a otro archivo puede no haber nada de esa cifra.
    ...(cuadro.length || apartados.length ? [] : [crear("p", { textContent: "De este archivo no se ha medido." })]),
  );
  $("calculo").showPopover();
  $("calculo").scrollTop = 0;
  deQuien = id;
  senalarBotones();
}

function botonDeTodas(calculo) {
  return crear("button", {
    type: "button", className: "info", textContent: "!", title: "Ver todas sus cifras", ariaLabel: "Ver todas sus cifras",
    onclick: () => {
      metrica = null;
      mostrar(calculo);
      acomodar(parseFloat($("calculo").style.top));
    },
  });
}

function flecha() {
  const texto = `Volver a ${partida.ruta}`;
  return crear("button", {
    type: "button", className: "volver", textContent: "←", title: texto, ariaLabel: texto,
    onclick: () => saltar(partida.id),
  });
}

/* Un video los tiene en su pista y en su televisor: los dos dicen que su tarjeta está abierta. */
function senalarBotones() {
  for (const boton of document.querySelectorAll("[data-calculo]")) {
    boton.ariaExpanded = String(Number(boton.dataset.calculo) === deQuien && boton.dataset.metrica === (metrica ?? ""));
  }
}

/* Bajo cada cifra, la menor y la mayor de las que se comparan, también con su color. */
function comparacion(cuadro, frente) {
  const titulo = frente ? crear("span", { className: "leyenda" }, `${frente}:`,
    crear("b", { className: "mayor", textContent: "mayor" }),
    crear("b", { className: "menor", textContent: "menor" }),
    crear("b", { className: "especial", textContent: "caso especial" }))
    : crear("span", { className: "leyenda", textContent: "Sin comparar" });
  return crear("section", { className: "comparacion" },
    crear("h4", {}, titulo),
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
