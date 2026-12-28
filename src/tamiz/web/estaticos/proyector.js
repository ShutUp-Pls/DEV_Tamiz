/* El reproductor de la vista previa: un solo video, sin línea de tiempo que compartir con nadie. Es el de
   las cajas; en los grupos los videos van en pistas. */

import { $, rotuloDeConversion } from "./comun.js";
import { botonFotograma } from "./fotograma.js";
import { crearVideo, soltarVideo } from "./reproductor.js";
import { deslizador, limitar, minutos } from "./tiempo.js";

/* Al recorrer las tarjetas con las flechas no se pide cada video por el que se pasa. */
const REPOSO_MS = 200;

/* { archivo, video, alFallar }. El video es null hasta que hace falta. */
let puesto = null;
let aviso = 0;

/* `hayVideos` deja sitio a los mandos en toda la caja: al pasar por una imagen, nada se mueve. */
export function prepararProyector(hayVideos) {
  $("proyector").hidden = !hayVideos;
}

/* Pone el video sobre `nodo`, donde ya se ve su miniatura. Si es el que estaba, sigue por donde iba. */
export function proyectar(archivo, nodo, alFallar) {
  if (puesto?.archivo.id === archivo.id && puesto.nodo === nodo) return;
  apagar();
  puesto = { archivo, nodo, alFallar, video: null };
  $("proyector").classList.remove("sin-video");
  $("regla-video").ariaValueMax = archivo.duracion.toFixed(1);
  $("camara-video").replaceChildren(botonFotograma(archivo, posicion));
  aviso = setTimeout(encender, REPOSO_MS);
  pintar();
}

export function apagar() {
  clearTimeout(aviso);
  $("proyector").classList.add("sin-video");
  if (!puesto) return;
  if (puesto.video) {
    soltarVideo(puesto.video);
    puesto.video.remove();
    puesto.conversion.remove();
  }
  puesto = null;
}

function encender() {
  clearTimeout(aviso);
  if (!puesto || puesto.video) return;
  const este = puesto;
  const conversion = rotuloDeConversion();
  este.conversion = conversion.nodo;
  este.video = crearVideo(este.archivo.id, este.alFallar, conversion.mostrar);
  for (const suceso of ["play", "pause", "ended", "seeking"]) este.video.addEventListener(suceso, pintar);
  este.nodo.append(conversion.nodo, este.video);
}

const total = () => puesto?.archivo.duracion || 0.1;
const posicion = () => puesto?.video?.currentTime ?? 0;

function pintar() {
  if (!puesto) return;
  const { video } = puesto;
  const tocando = Boolean(video && !video.paused && !video.ended);
  const t = Math.min(posicion(), total());
  $("tocar-video").textContent = tocando ? "Pausar" : "Reproducir";
  $("reloj-video").textContent = `${minutos(t)} / ${minutos(total())}`;
  $("regla-video").firstElementChild.style.width = `${(100 * t) / total()}%`;
  $("regla-video").ariaValueNow = t.toFixed(1);
  $("regla-video").ariaValueText = minutos(t);
  if (tocando) requestAnimationFrame(pintar);
}

function irA(t) {
  encender();
  if (!puesto) return;
  puesto.video.currentTime = limitar(t, 0, Math.max(0, total() - 0.05));
  pintar();
}

$("tocar-video").onclick = () => {
  encender();
  if (!puesto) return;
  const { video } = puesto;
  if (!video.paused && !video.ended) video.pause();
  // Se puede interrumpir pasando a otro archivo antes de que arranque.
  else video.play().catch(() => {});
};
deslizador($("regla-video"), { total, posicion, irA });
const detener = () => puesto?.video?.pause();
document.addEventListener("visibilitychange", () => { if (document.hidden) detener(); });
document.addEventListener("detener", detener);
