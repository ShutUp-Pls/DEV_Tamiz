/* Lo que comparten las dos líneas de tiempo: la de las pistas y la de los compilados. */

import { crear } from "./comun.js";

export const limitar = (x, minimo, maximo) => Math.min(maximo, Math.max(minimo, x));

/* Cuánto avanza el archivo por cada segundo de la línea en ese tramo. */
export const ritmo = (x) => (x.hasta - x.desde) / (x.fin - x.inicio);

export function minutos(s, decimales = 1) {
  const redondo = Number(s.toFixed(decimales));
  const resto = (redondo % 60).toFixed(decimales).padStart(decimales ? 3 + decimales : 2, "0");
  return `${Math.floor(redondo / 60)}:${resto}`;
}

export function situar(nodo, inicio, fin, origen, largo) {
  nodo.style.left = `${(100 * (inicio - origen)) / largo}%`;
  nodo.style.width = `${(100 * (fin - inicio)) / largo}%`;
  return nodo;
}

/* Las del trozo de línea que se ve, de `origen` a `origen + largo`. */
export function marcasDeRegla(largo, origen = 0) {
  const pasos = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600];
  const paso = pasos.find((x) => largo / x <= 10) ?? largo / 10;
  const marcas = [];
  for (let n = Math.ceil(origen / paso - 1e-6); n * paso < origen + largo * 0.97; n += 1) {
    const t = n * paso;
    const marca = crear("span", { textContent: minutos(t, paso < 1 ? 1 : 0) });
    marca.style.left = `${(100 * (t - origen)) / largo}%`;
    marcas.push(marca);
  }
  return marcas;
}

/* Un nodo que se recorre arrastrando o, con el foco puesto, como cualquier deslizador. `ventana` es el
   trozo de la línea que ocupa su ancho. */
export function deslizador(zona, { total, posicion, irA, ventana = () => ({ origen: 0, largo: total() }) }) {
  const segunRaton = (e) => {
    const caja = zona.getBoundingClientRect();
    const { origen, largo } = ventana();
    irA(origen + ((e.clientX - caja.left) / caja.width) * largo);
  };
  zona.onpointerdown = (e) => { zona.setPointerCapture(e.pointerId); segunRaton(e); };
  zona.onpointermove = (e) => { if (zona.hasPointerCapture(e.pointerId)) segunRaton(e); };
  zona.onkeydown = (e) => {
    const destino = {
      ArrowLeft: posicion() - 1, ArrowRight: posicion() + 1, Home: 0, End: total(),
    }[e.key];
    if (destino === undefined) return;
    e.preventDefault();
    irA(destino);
  };
}
