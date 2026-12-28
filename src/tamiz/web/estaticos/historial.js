/* Volver atrás: Ctrl+Z deshace lo último, sea del grupo que sea, y el reloj junto al nombre enseña los pasos
   de un grupo para volver a cualquiera de ellos. Lo eliminado sale de la papelera del sistema. */

import { $, avisar, crear, dibujar, hayDialogo, intentar, ocultarGlobo, pedir } from "./comun.js";

let grupo = null;
let trabajando = false;
let alVolver = async () => {};
let nombrar = () => "";

/* `volver(numero)` se llama cuando ya se ha deshecho o rehecho algo, con el grupo donde se nota, y
   `nombre(numero)` da el de un grupo. */
export function iniciarHistorial({ volver, nombre }) {
  alVolver = volver;
  nombrar = nombre;
}

/* De uno en uno: dos seguidos se pisarían. */
async function enviar(cuerpo) {
  if (trabajando) return null;
  trabajando = true;
  try {
    const hecho = await pedir("/api/historial", cuerpo);
    if (hecho.ajenos) return hecho;
    await alVolver(hecho.grupo);
    if (hecho.fallos.length) avisar(hecho.fallos.join(" "));
    return hecho;
  } finally {
    trabajando = false;
  }
}

document.addEventListener("keydown", (e) => {
  if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== "z") return;
  // Mientras se escribe, deshace lo escrito.
  if (e.target.closest?.("input:not([type=checkbox], [type=radio]), textarea")) return;
  if (hayDialogo() || document.body.dataset.arrastrando) return;
  e.preventDefault();
  if (e.repeat) return;
  intentar(async () => {
    const hecho = await enviar({});
    if (hecho && !hecho.fallos.length) avisar(`Deshecho: ${enMedio(hecho.pasos[0])}.`);
  });
});

const enMedio = (texto) => texto[0].toLowerCase() + texto.slice(1);

/* La ventana con los pasos de un grupo */

export async function abrirHistorial(numero) {
  grupo = numero;
  ocultarGlobo();
  document.dispatchEvent(new Event("detener"));
  $("historial-titulo").textContent = `Historial de «${nombrar(numero)}»`;
  await pintar();
  $("historial").showModal();
}

async function pintar() {
  const { pasos } = await pedir(`/api/historial?grupo=${grupo}`);
  const actual = pasos.find((p) => !p.deshecho)?.id ?? 0;
  $("historial-ajenos").hidden = true;
  $("historial-pasos").replaceChildren(...pasos.map((p) => fila(p, actual)),
    fila({ id: 0, texto: pasos.length ? "Como estaba antes" : "Aún no hay cambios", deshecho: false }, actual));
}

const cuando = (momento) => new Date(1000 * momento).toLocaleString("es", { dateStyle: "medium", timeStyle: "short" });

function fila({ id, texto, momento, deshecho }, actual) {
  const aqui = id === actual;
  const boton = crear("button", {
    type: "button", disabled: aqui, ariaCurrent: aqui ? "step" : null,
    title: aqui ? "" : deshecho ? "Rehacer hasta aquí" : "Volver a como quedó tras este paso",
    onclick: () => intentar(() => volver(id)),
  }, crear("span", { textContent: texto }), crear("small", {
    textContent: [aqui && "ahora", deshecho && "deshecho", momento && cuando(momento)].filter(Boolean).join(" · "),
  }));
  boton.classList.toggle("deshecho", deshecho);
  return crear("li", {}, boton);
}

async function volver(hasta, confirmado = false) {
  const hecho = await enviar({ grupo, hasta, confirmado });
  if (!hecho) return;
  if (!hecho.ajenos) {
    await pintar();
    $("historial-pasos").querySelector("button:enabled")?.focus();
    return;
  }
  $("historial-lista-ajenos").replaceChildren(...hecho.ajenos.map((texto) => crear("li", { textContent: texto })));
  $("historial-ajenos").hidden = false;
  $("historial-seguir").onclick = () => intentar(() => volver(hasta, true));
  $("historial-seguir").focus();
}

$("historial-no").onclick = () => { $("historial-ajenos").hidden = true; };
$("historial-cerrar").onclick = () => $("historial").close();
$("ver-historial").append(dibujar("historial"));
