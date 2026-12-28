/* Un tiempo que se ajusta sin escribirlo: se elige una unidad y las flechas la suman o la restan. Con
   Mayús van de cinco en cinco, y si se mantienen pulsadas siguen solas. */

import { crear } from "./comun.js";
import { limitar } from "./tiempo.js";

const UNIDADES = [
  { nombre: "horas", ms: 3_600_000, antes: "", cifras: 1, vuelta: Infinity },
  { nombre: "minutos", ms: 60_000, antes: ":", cifras: 2, vuelta: 60 },
  { nombre: "segundos", ms: 1000, antes: ":", cifras: 2, vuelta: 60 },
  { nombre: "milisegundos", ms: 1, antes: ".", cifras: 3, vuelta: 1000 },
];
const DE_GOLPE = 5;
const ESPERA_MS = 400;
const REPETICION_MS = 70;

/* `alCambiar(segundos)` recibe el tiempo nuevo. Quien lo use decide si vale y lo devuelve con `poner`. */
export function campoDeTiempo(nodo, nombre, alCambiar) {
  let [ahora, tope] = [0, 0];
  let elegida = UNIDADES[2];
  const botones = UNIDADES.map((u) => {
    const boton = crear("button", { type: "button", className: "unidad", title: `Elegir ${u.nombre}` });
    boton.onclick = () => elegir(u);
    return boton;
  });

  function elegir(unidad) {
    elegida = unidad;
    botones.forEach((boton, i) => { boton.ariaPressed = String(UNIDADES[i] === elegida); });
    flechas.forEach((flecha, i) => {
      flecha.ariaLabel = `${nombre}: ${i ? "restar" : "sumar"} ${elegida.nombre}`;
    });
  }
  const mover = (pasos) => {
    const destino = limitar(ahora + pasos * elegida.ms, 0, tope);
    if (destino !== ahora) alCambiar(destino / 1000);
  };
  const flechas = [1, -1].map((sentido) => {
    const flecha = crear("button", {
      type: "button", className: sentido > 0 ? "sube" : "baja",
      title: `${sentido > 0 ? "Sumar" : "Restar"} 1 a la unidad elegida; con Mayús, ${DE_GOLPE}`,
    });
    const paso = (e) => mover(sentido * (e.shiftKey ? DE_GOLPE : 1));
    let repeticion = 0;
    const parar = () => clearInterval(repeticion);
    flecha.onpointerdown = (e) => {
      if (e.button) return;
      flecha.setPointerCapture(e.pointerId);
      paso(e);
      parar();
      const desde = performance.now() + ESPERA_MS;
      repeticion = setInterval(() => {
        // Si se ha quitado de la página a mitad, nadie avisará de que se ha soltado.
        if (!flecha.isConnected || flecha.closest("[hidden]")) parar();
        else if (performance.now() >= desde) paso(e);
      }, REPETICION_MS);
    };
    flecha.onpointerup = flecha.onpointercancel = flecha.onlostpointercapture = parar;
    // Con el teclado llega un clic sin pulsación del ratón.
    flecha.onclick = (e) => { if (!e.detail) paso(e); };
    return flecha;
  });
  nodo.classList.add("campo-tiempo");
  nodo.role = "group";
  nodo.ariaLabel = nombre;
  nodo.replaceChildren(...botones.flatMap((boton, i) => [UNIDADES[i].antes, boton]),
    crear("span", { className: "flechas" }, ...flechas));
  elegir(elegida);

  return {
    /* `vacio`: aún no hay nada elegido, y se enseña atenuado desde dónde se empezaría. */
    poner(segundos, total, vacio) {
      [ahora, tope] = [segundos, total].map((s) => Math.round(1000 * s));
      nodo.classList.toggle("vacio", vacio);
      botones.forEach((boton, i) => {
        const { ms, vuelta, cifras, nombre: unidad } = UNIDADES[i];
        const cuantas = Math.floor(ahora / ms) % vuelta;
        boton.textContent = String(cuantas).padStart(cifras, "0");
        boton.ariaLabel = `${cuantas} ${unidad}`;
        // Las que el video no alcanza no se pueden elegir.
        boton.disabled = ms > 1000 && tope < ms;
      });
      if (elegida.ms > 1000 && tope < elegida.ms) elegir(UNIDADES[2]);
    },
  };
}
