/* Lo que comparten las dos líneas de tiempo: la de las pistas y la de los compilados. */

import { crear } from "./comun.js";

const VENTANA_MINIMA_S = 2;
const ANCHO_DE_MARCA_PX = 58;

export const limitar = (x, minimo, maximo) => Math.min(maximo, Math.max(minimo, x));

/* Cuánto avanza el archivo por cada segundo de la línea en ese tramo. */
export const ritmo = (x) => (x.hasta - x.desde) / (x.fin - x.inicio);

/* A un archivo partido en `tramos`, cada uno con lo que ocupa en la línea y en el propio archivo: el que se
   está viendo en el instante `t` de la línea o, si no es ninguno, el más cercano. */
export function tramoEn(tramos, t) {
  const lejos = (x) => Math.max(x.inicio - t, t - x.fin, 0);
  return tramos.reduce((a, b) => (lejos(b) < lejos(a) ? b : a));
}

/* Qué segundo del archivo corresponde al `t` de la línea. Fuera de sus tramos, el borde más cercano. */
export function enElArchivo(tramos, t) {
  const x = tramoEn(tramos, t);
  return x.desde + (limitar(t, x.inicio, x.fin) - x.inicio) * ritmo(x);
}

/* Y al revés: dónde cae en la línea un segundo del archivo. */
export function enLaLinea(tramos, t) {
  const x = tramos.find(({ hasta }) => t <= hasta) ?? tramos.at(-1);
  return x.inicio + (limitar(t, x.desde, x.hasta) - x.desde) / ritmo(x);
}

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

/* De segundos a sitio en la línea, contando con lo que se haya acercado: cada pieza guarda los suyos y CSS
   la coloca según la ventana. */
export function ubicar(nodo, inicio, fin) {
  nodo.classList.add("ubicado");
  nodo.style.setProperty("--a", inicio);
  nodo.style.setProperty("--b", fin);
  return nodo;
}

/* Cuánto acerca un pellizco, que el navegador cuenta como la rueda con Ctrl. Una rueda de verdad da pasos
   mucho mayores: por eso el tope. */
export const aumentoDe = (e) => limitar(Math.exp(-e.deltaY * (e.deltaMode ? 33 : 1) / 100), 0.8, 1.25);

/* El trozo de la línea, de `origen` a `origen + largo`, que ocupa todo su ancho. Entera, salvo que se
   acerque: pellizcando, con Ctrl y la rueda o llamando a `acercar`. De lado se recorre con dos dedos, con
   Mayús y la rueda o con la `barra`.

   `lienzo` es quien contiene lo ubicado; `marcas`, lo que mide su ancho y lleva los tiempos; `zona`, donde
   se atienden los gestos. */
export function crearVentana({ lienzo, marcas, barra, zona, total, posicion, alMover = () => {} }) {
  const v = { origen: 0, largo: 1 };
  const minimo = () => Math.min(VENTANA_MINIMA_S, total());
  v.entera = () => v.largo > total() - 0.01;
  v.enMinimo = () => v.largo <= VENTANA_MINIMA_S;
  v.enmarcar = (origen, largo = v.largo) => {
    v.largo = limitar(largo, minimo(), total());
    v.origen = limitar(origen, 0, total() - v.largo);
    lienzo.style.setProperty("--origen", v.origen);
    lienzo.style.setProperty("--largo", v.largo);
    marcas.replaceChildren(...marcasDeRegla(v.largo, v.origen, marcas.clientWidth / ANCHO_DE_MARCA_PX));
    barra.hidden = v.entera();
    barra.firstElementChild.style.width = `${(100 * total()) / v.largo}%`;
    const sitio = (v.origen / total()) * barra.scrollWidth;
    if (Math.abs(barra.scrollLeft - sitio) > 1) barra.scrollLeft = sitio;
    alMover();
  };
  /* Lo que hay en `ancla` no se mueve de sitio. */
  v.acercar = (aumento, ancla = posicion()) => {
    const parte = limitar((ancla - v.origen) / v.largo, 0, 1);
    const largo = limitar(v.largo / aumento, minimo(), total());
    v.enmarcar(ancla - parte * largo, largo);
  };
  /* Si el instante se sale de lo que se ve, la línea lo sigue. */
  v.asomar = () => {
    const t = posicion();
    if (t < v.origen || t > v.origen + v.largo) v.enmarcar(t - 0.08 * v.largo);
  };
  new ResizeObserver(() => { if (marcas.clientWidth) v.enmarcar(v.origen); }).observe(marcas);
  barra.onscroll = () => {
    if (barra.hidden) return;
    const origen = (barra.scrollLeft / barra.scrollWidth) * total();
    if (Math.abs(origen - v.origen) > (1.5 * total()) / barra.scrollWidth) v.enmarcar(origen);
  };
  zona.addEventListener("wheel", (e) => {
    const caja = marcas.getBoundingClientRect();
    const enLaLinea = e.clientX >= caja.left;
    // Al recorrer las pistas hacia abajo, los dedos siempre se van algo de lado.
    const deLado = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.shiftKey ? e.deltaY : 0;
    if (e.ctrlKey || e.metaKey) {
      if (enLaLinea) v.acercar(aumentoDe(e), v.origen + ((e.clientX - caja.left) / caja.width) * v.largo);
    } else if (deLado && enLaLinea) v.enmarcar(v.origen + (deLado / caja.width) * v.largo);
    else return;
    e.preventDefault();
  }, { passive: false });
  return v;
}

/* Las del trozo de línea que se ve, de `origen` a `origen + largo`. */
function marcasDeRegla(largo, origen, caben) {
  const pasos = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600];
  const maximo = limitar(caben, 2, 10);
  const paso = pasos.find((x) => largo / x <= maximo) ?? largo / maximo;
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
