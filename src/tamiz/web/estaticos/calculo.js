/* Tarjeta flotante con el cálculo de un archivo. El servidor manda el texto; aquí se coloca.

   Es un popover del navegador: se cierra solo al pulsar fuera. */

import { $, avisar, crear } from "./comun.js";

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

function mostrar({ ruta, avisos, apartados }, boton) {
  const cerrar = crear("button", { type: "button", className: "cerrar", textContent: "✕", ariaLabel: "Cerrar" });
  cerrar.onclick = () => $("calculo").hidePopover();
  $("calculo").replaceChildren(
    crear("header", {}, crear("h3", { textContent: ruta, title: ruta }), cerrar),
    ...avisos.map((texto) => crear("p", { className: "pendiente", textContent: texto })),
    ...apartados.map(apartado),
  );
  $("calculo").showPopover();
  $("calculo").scrollTop = 0;
  situar(boton);
}

function apartado({ titulo, resultado, lineas, tabla }) {
  return crear("section", {},
    crear("h4", {}, titulo, crear("b", { textContent: resultado })),
    ...lineas.map((texto) => crear("p", { textContent: texto })),
    ...(tabla.length ? [cuadro(tabla)] : []));
}

function cuadro([cabecera, ...filas]) {
  const fila = (celdas, tipo) => crear("tr", {}, ...celdas.map((x) => crear(tipo, { textContent: x })));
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
  deQuien = null;
  if (pulsado) pulsado.ariaExpanded = "false";
});
