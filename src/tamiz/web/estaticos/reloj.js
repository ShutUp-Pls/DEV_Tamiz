/* El reloj de una barra de reproducción, con sus dos botones: reproducir o pausar, y detener.

   Marca un tiempo propio y los videos lo siguen. Ninguno hace de guía, porque cualquiera puede empezar
   tarde, acabar antes o tener un corte. Funciona también sin nadie que lo siga. */

import { crear, dibujar } from "./comun.js";
import { limitar } from "./tiempo.js";

const PASO_MAXIMO_S = 0.25;

/* `pintar()` se llama cuando cambia algo de lo que se ve. Quien lo sigue es un objeto con:
     listo(ahora)       ¿pueden avanzar todos los que lleva?
     acompanar(avanza)  pone a cada uno en su sitio; con `avanza`, reproduciendo
     saltar()           se ha ido a otro instante, o se ha arrancado o parado
     detener()          todos en pausa, sin esperar al siguiente latido */
export function crearReloj(pintar) {
  let seguidor = null;
  let latiendo = false;
  let anterior = 0;
  const boton = (titulo, alPulsar) => crear("button", {
    type: "button", className: "accion", title: titulo, ariaLabel: titulo, onclick: alPulsar,
  });
  const tocar = boton("Reproducir", () => reloj.alternar());
  const parar = boton("Detener y volver al principio", () => reloj.parar());
  parar.append(dibujar("parar"));

  const mostrar = () => {
    if (tocar.dataset.tocando !== String(reloj.tocando)) {
      tocar.dataset.tocando = reloj.tocando;
      tocar.title = tocar.ariaLabel = reloj.tocando ? "Pausar" : "Reproducir";
      tocar.replaceChildren(dibujar(reloj.tocando ? "pausar" : "tocar"));
    }
    tocar.disabled = !reloj.total;
    parar.disabled = !reloj.total || (!reloj.tocando && !reloj.posicion);
    pintar();
  };

  const reloj = {
    total: 0, posicion: 0, tocando: false, botones: [tocar, parar],
    /* Con cero no hay nada que reproducir. */
    medir(total) {
      reloj.total = total;
      if (!total) reloj.tocando = false;
      reloj.irA(reloj.posicion);
    },
    irA(t) {
      reloj.posicion = limitar(t, 0, reloj.total);
      seguidor?.saltar();
      mostrar();
    },
    alternar() {
      if (reloj.tocando) reloj.detener();
      else reloj.tocar();
    },
    tocar() {
      if (!reloj.total) return;
      if (reloj.posicion >= reloj.total - 0.05) reloj.posicion = 0;
      reloj.tocando = true;
      seguidor?.saltar();
      despertar();
      mostrar();
    },
    detener() {
      if (!reloj.tocando) return;
      reloj.tocando = false;
      seguidor?.saltar();
      seguidor?.detener();
      mostrar();
    },
    parar() {
      reloj.detener();
      reloj.irA(0);
    },
    seguir(nuevo) {
      seguidor = nuevo;
      despertar();
    },
    soltar(este) {
      if (seguidor === este) seguidor = null;
    },
  };

  const despertar = () => {
    if (latiendo) return;
    latiendo = true;
    anterior = performance.now();
    requestAnimationFrame(latir);
  };
  const latir = (ahora) => {
    latiendo = seguidor !== null || reloj.tocando;
    if (!latiendo) return;
    const paso = Math.min((ahora - anterior) / 1000, PASO_MAXIMO_S);
    anterior = ahora;
    const avanza = reloj.tocando && (seguidor?.listo(ahora) ?? true);
    if (avanza) {
      reloj.posicion = Math.min(reloj.total, reloj.posicion + paso);
      if (reloj.posicion >= reloj.total) reloj.tocando = false;
      mostrar();
    }
    seguidor?.acompanar(avanza && reloj.tocando);
    requestAnimationFrame(latir);
  };

  // En una pestaña oculta el reloj se detiene, pero los videos no.
  document.addEventListener("visibilitychange", () => { if (document.hidden) reloj.detener(); });
  document.addEventListener("detener", reloj.detener);
  return reloj;
}
