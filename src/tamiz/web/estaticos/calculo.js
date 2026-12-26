/* Tarjeta flotante con el cálculo de un archivo: primero el cuadro para decidir de un vistazo y
   después las explicaciones. El servidor manda el texto y los colores; aquí se colocan.

   Es un popover del navegador: se cierra solo al pulsar fuera. */

import { $, avisar, crear, ocultarGlobo, valor } from "./comun.js";

const MARGEN = 8;

let deQuien = null;
let pulsado = null;

export function botonCalculo(archivo) {
  const boton = crear("button", {
    type: "button", className: "info", textContent: "!", title: "Cómo se ha calculado",
    ariaLabel: `Cómo se ha calculado ${archivo.ruta}`, ariaExpanded: "false",
  });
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
    try {
      const respuesta = await fetch(`/api/archivos/${archivo.id}/calculo`);
      if (!respuesta.ok) throw new Error(respuesta.status);
      mostrar(await respuesta.json(), boton);
      deQuien = archivo.id;
      pulsado = boton;
      boton.ariaExpanded = "true";
    } catch {
      avisar("No se pudo cargar el cálculo.");
    }
  };
  return boton;
}

function mostrar({ ruta, sugerido, avisos, cuadro, apartados }, boton) {
  const cerrar = crear("button", { type: "button", className: "cerrar", textContent: "✕", ariaLabel: "Cerrar" });
  cerrar.onclick = () => $("calculo").hidePopover();
  $("calculo").replaceChildren(
    crear("header", {}, crear("h3", { textContent: ruta, title: ruta }), cerrar),
    comparacion(cuadro, sugerido),
    ...avisos.map((texto) => crear("p", { className: "pendiente", textContent: texto })),
    ...apartados.map(apartado),
  );
  $("calculo").showPopover();
  $("calculo").scrollTop = 0;
  situar(boton);
}

/* Bajo cada cifra, la menor y la mayor del grupo, también con su color. */
function comparacion(cuadro, sugerido) {
  // Donde no se compite no hay sugerencia: solo sus medidas.
  const titulo = sugerido === null ? [crear("span", { className: "leyenda", textContent: "Sin comparar" })] : [
    crear("span", { className: "leyenda" }, "Frente al grupo:",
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
  return extremos.flatMap((extremo, i) => [...(i ? [" – "] : []), ...tenir([extremo])]);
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
  const { offsetWidth: ancho, offsetHeight: alto, style } = $("calculo");
  const caja = boton.getBoundingClientRect();
  const aLaDerecha = caja.right + MARGEN + ancho <= innerWidth - MARGEN;
  const izquierda = aLaDerecha ? caja.right + MARGEN : caja.left - MARGEN - ancho;
  style.left = `${Math.max(MARGEN, izquierda)}px`;
  style.top = `${Math.max(MARGEN, Math.min(caja.top, innerHeight - alto - MARGEN))}px`;
}

$("calculo").addEventListener("toggle", (e) => {
  if (e.newState !== "closed") return;
  ocultarGlobo();
  deQuien = null;
  if (pulsado) pulsado.ariaExpanded = "false";
});
