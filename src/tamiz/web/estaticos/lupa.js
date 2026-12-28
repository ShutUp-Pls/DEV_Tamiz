/* Acercar lo que se ve, sea imagen o video: pellizcando en el panel táctil, o con Ctrl y la rueda.

   Lo que hay bajo el puntero no se mueve de sitio. Una vez cerca, se recorre arrastrando o con dos dedos.
   Todas las pantallas de una misma zona se acercan a la vez y al mismo punto: es como se comparan. */

import { seguirPuntero } from "./arrastre.js";
import { crear } from "./comun.js";
import { aumentoDe, limitar } from "./tiempo.js";

const MAXIMO = 16;
const REPOSO_MS = 350;

/* `pantallas` es el selector de cada una dentro de la zona. Lo que contienen se amplía desde CSS, con las
   variables --zoom, --x e --y; las dos últimas, en partes del tamaño de la pantalla. */
export function crearLupa(zona, pantallas) {
  let [zoom, x, y] = [1, 0, 0];
  let ultimoGesto = -Infinity;
  const entero = crear("button", { type: "button", className: "lupa", title: "Volver a verlo entero" });

  const poner = (nuevoZoom, nuevaX, nuevaY) => {
    zoom = nuevoZoom < 1.01 ? 1 : Math.min(nuevoZoom, MAXIMO);
    const tope = (zoom - 1) / 2;
    [x, y] = [limitar(nuevaX, -tope, tope), limitar(nuevaY, -tope, tope)];
    zona.style.setProperty("--zoom", zoom);
    zona.style.setProperty("--x", x);
    zona.style.setProperty("--y", y);
    zona.toggleAttribute("data-ampliado", zoom > 1);
    entero.textContent = `×${zoom.toFixed(1).replace(".", ",")}`;
    entero.ariaLabel = `Ampliado ${entero.textContent}. Volver a verlo entero`;
    if (zoom === 1) entero.remove();
    else if (!entero.isConnected) zona.append(entero);
  };
  const restablecer = () => poner(1, 0, 0);
  entero.onclick = restablecer;

  zona.addEventListener("wheel", (e) => {
    const caja = e.target.closest(pantallas)?.getBoundingClientRect();
    const pellizco = e.ctrlKey || e.metaKey;
    if (!pellizco && (zoom === 1 || !caja)) return;
    // También fuera de una pantalla: si no, se ampliaría la página entera.
    e.preventDefault();
    if (!caja) return;
    ultimoGesto = e.timeStamp;
    if (!pellizco) {
      poner(zoom, x - e.deltaX / caja.width, y - e.deltaY / caja.height);
      return;
    }
    const desdeElCentro = [(e.clientX - caja.left) / caja.width - 0.5, (e.clientY - caja.top) / caja.height - 0.5];
    const nuevo = limitar(zoom * aumentoDe(e), 1, MAXIMO);
    poner(nuevo, ...[x, y].map((lugar, i) => desdeElCentro[i] - ((desdeElCentro[i] - lugar) * nuevo) / zoom));
  }, { passive: false });

  zona.addEventListener("pointerdown", (inicio) => {
    const caja = inicio.target.closest(pantallas)?.getBoundingClientRect();
    if (zoom === 1 || inicio.button || !caja || inicio.target.closest("button, label")) return;
    const [x0, y0] = [x, y];
    seguirPuntero(inicio, {
      mover(e) {
        zona.dataset.desplazando = "si";
        poner(zoom, x0 + (e.clientX - inicio.clientX) / caja.width, y0 + (e.clientY - inicio.clientY) / caja.height);
      },
      soltar() { delete zona.dataset.desplazando; },
    });
  });
  return {
    restablecer,
    /* El impulso de un panel táctil sigue llegando cuando los dedos ya se han levantado. */
    enUso: (e) => e.timeStamp - ultimoGesto < REPOSO_MS,
  };
}
