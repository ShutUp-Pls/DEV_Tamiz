/* Los símbolos junto a cada pista, televisor o tarjeta: uno por cada cosa en la que destaca un archivo, para
   bien, para mal o por curiosidad. El dibujo dice de qué se trata y el color, cuál de las tres. Al
   pulsarlo se abre solo eso: su valor y de dónde sale. Todo junto está en el botón de información. */

import { botonMetrica } from "./calculo.js";
import { $, abrirMenu, crear, ocultarGlobo, simbolo } from "./comun.js";

const CLAVE = "tamiz.decisivos";

/* Lo que llevan dos archivos o más: no ayuda a distinguirlos. */
let repetidos = new Set();

const firma = (c) => `${c.clave} ${c.marca}`;
const destacadas = ({ cifras, rasgos = [] }) => [...cifras, ...rasgos].filter((c) => c.marca);

/* Hay que llamarla con todos los del grupo antes de pedir los símbolos de cualquiera. */
export function contarSimbolos(archivos) {
  const cuantos = new Map();
  for (const s of archivos.flatMap((a) => destacadas(a).map(firma))) cuantos.set(s, (cuantos.get(s) ?? 0) + 1);
  repetidos = new Set([...cuantos].filter(([, n]) => n > 1).map(([s]) => s));
}

/* `cargar(id)` da la explicación, si no es la del grupo. */
export function simbolosDe(archivo, cargar) {
  return destacadas(archivo).map((c) => {
    const boton = botonMetrica(archivo, c, cargar);
    // Entre un compilado y su fuente no se cuentan: solo son dos.
    if (!cargar && repetidos.has(firma(c))) boton.dataset.repetido = "si";
    return boton;
  });
}

/* En qué destaca y, si algún compilado lo necesita, el botón que lleva a esa parte. `irAUso(uso)` la
   enfirma. */
export function insignias(archivo, irAUso, usos = archivo.usos) {
  const nodos = archivo.cifras ? simbolosDe(archivo) : [];
  if (usos.length) nodos.push(botonDeCompilado(usos, (uso) => irAUso(uso, archivo.id)));
  return crear("div", { className: "insignias" }, ...nodos);
}

export function botonDeCompilado(usos, irAUso) {
  const [primero] = usos;
  const uno = usos.length === 1;
  const papel = primero.papel[0].toUpperCase() + primero.papel.slice(1);
  const boton = simbolo("compilado", uno ? `${papel} del compilado ${primero.nombre}. Pulsa para ver esa parte.`
    : `Cubre partes de ${usos.length} compilados. Pulsa para elegir cuál ver.`, "button");
  boton.type = "button";
  if (!uno) boton.append(String(usos.length));
  boton.onclick = () => {
    ocultarGlobo();
    if (uno) irAUso(primero);
    else abrirMenu(boton, usos.map((u) => ({ texto: u.nombre, detalle: u.papel, alElegir: () => irAUso(u) })));
  };
  return boton;
}

/* El interruptor de arriba: enfirmarlos todos, o solo los que distinguen a un archivo de los demás. */
function poner(soloDecisivos) {
  $("decisivos").ariaChecked = String(soloDecisivos);
  document.body.toggleAttribute("data-decisivos", soloDecisivos);
}
$("decisivos").onclick = () => {
  const soloDecisivos = $("decisivos").ariaChecked !== "true";
  poner(soloDecisivos);
  localStorage.setItem(CLAVE, soloDecisivos ? "si" : "");
};
poner(Boolean(localStorage.getItem(CLAVE)));
