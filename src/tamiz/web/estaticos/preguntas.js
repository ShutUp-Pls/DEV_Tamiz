/* Las dos preguntas que tapan la página hasta que se contestan: qué hacer con unas partes elegidas de un
   compilado, y si de verdad van unos archivos a la papelera. Con Escape no se hace nada. */

import { $, contar, crear, mb, ocultarGlobo, tipoDe } from "./comun.js";
import { minutos } from "./tiempo.js";

const NOMBRES_A_LA_VISTA = 8;
/* Menos que esto no es un video, ni una diferencia. */
const APENAS_S = 0.1;

/* Abre el diálogo y espera al botón. Devuelve su `value`, o "" si se ha cerrado de otra forma. */
function esperarRespuesta(dialogo) {
  ocultarGlobo();
  document.dispatchEvent(new Event("detener"));
  dialogo.returnValue = "";
  dialogo.showModal();
  return new Promise((listo) => {
    dialogo.addEventListener("close", () => listo(dialogo.returnValue), { once: true });
  });
}

/* Las partes ya están elegidas y suman `elegido` segundos de `total`. Devuelve { quitar, sustituir }, o
   null si solo se querían elegir. */
export async function preguntarPorLasPartes({ titulo, cuantas, elegido, total, quitar, destino }) {
  $("partes-titulo").textContent = titulo;
  $("partes-resumen").textContent = `${cuantas === 1 ? "1 parte" : `${cuantas} partes`} · `
    + `${minutos(elegido)} de ${minutos(total)}`;
  $("partes-dejar").checked = !quitar;
  $("partes-quitar").checked = quitar;
  $("partes-dejar-dura").textContent = `quedarán ${minutos(elegido)}`;
  $("partes-quitar-dura").textContent = `quedarán ${minutos(Math.max(0, total - elegido))}`;
  $("partes-copia").textContent = `Crear una copia en ${destino}`;
  const valorar = () => {
    const queda = $("partes-quitar").checked ? total - elegido : elegido;
    const pega = queda < APENAS_S ? "No quedaría nada: es el video entero."
      : queda > total - APENAS_S ? "Quedaría igual: es el video entero." : "";
    $("partes-copia").disabled = $("partes-aplicar").disabled = Boolean(pega);
    $("partes-nota").textContent = pega
      || "Si lo aplicas a este archivo, el resultado ocupa su sitio y el original va a la papelera del sistema.";
  };
  $("partes-dejar").onchange = $("partes-quitar").onchange = valorar;
  valorar();
  const respuesta = await esperarRespuesta($("partes"));
  if (!["copia", "aplicar"].includes(respuesta)) return null;
  return { quitar: $("partes-quitar").checked, sustituir: respuesta === "aplicar" };
}

/* `pegas` son los avisos de lo que se perdería. Devuelve si se confirma. */
export async function confirmarPapelera(archivos, pegas) {
  const octetos = archivos.reduce((suma, a) => suma + a.tamano, 0);
  $("tirar-titulo").textContent = `¿Mover ${contar(archivos.length, tipoDe(archivos))} a la papelera?`;
  const resto = archivos.length - NOMBRES_A_LA_VISTA;
  // Decir «y 1 más» ocupa lo mismo que nombrarlo.
  const nombrados = resto > 1 ? archivos.slice(0, NOMBRES_A_LA_VISTA) : archivos;
  $("tirar-lista").replaceChildren(...nombrados.map((a) => crear("li", { textContent: a.ruta })),
    ...(resto > 1 ? [crear("li", { className: "datos", textContent: `y ${resto} más` })] : []));
  $("tirar-pegas").replaceChildren(...pegas.map((texto) => crear("p", { textContent: texto })));
  $("tirar-nota").textContent = `${mb(octetos)}. Con Ctrl+Z, o desde el historial, ${archivos.length === 1 ? "vuelve" : "vuelven"} a su sitio.`;
  return await esperarRespuesta($("tirar")) === "si";
}
