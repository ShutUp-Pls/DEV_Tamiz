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

export function marcasDeRegla(total) {
  const pasos = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600];
  const paso = pasos.find((x) => total / x <= 10) ?? total / 10;
  const marcas = [];
  for (let t = 0; t < total * 0.97; t += paso) {
    const marca = crear("span", { textContent: minutos(t, paso < 1 ? 1 : 0) });
    marca.style.left = `${(100 * t) / total}%`;
    marcas.push(marca);
  }
  return marcas;
}

/* Un nodo que se recorre arrastrando o, con el foco puesto, como cualquier deslizador. */
export function deslizador(zona, { total, posicion, irA }) {
  const segunRaton = (e) => {
    const caja = zona.getBoundingClientRect();
    irA(((e.clientX - caja.left) / caja.width) * total());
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

/* El navegador abre seis conexiones por nombre de servidor, y un video que ya tiene bastante
   retiene la suya varios segundos. Por eso los videos van por el otro nombre de este mismo
   equipo: así nunca hacen esperar a las decisiones ni a las miniaturas. */
const OTRO_NOMBRE = `http://${location.hostname === "localhost" ? "127.0.0.1" : "localhost"}:${location.port}`;

export function crearVideo(id, alFallar) {
  const video = crear("video", { muted: true, preload: "auto", playsInline: true });
  const ruta = `/medio/${id}`;
  video.onerror = () => {
    video.onerror = alFallar;
    video.src = ruta;
  };
  video.src = OTRO_NOMBRE + ruta;
  return video;
}

export function soltarVideo(video) {
  // Sin esto el navegador sigue descargando y retiene la conexión.
  video.onerror = null;
  video.pause();
  video.removeAttribute("src");
  video.load();
}
