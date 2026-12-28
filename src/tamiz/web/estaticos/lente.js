/* La lupa: un recuadro que amplía lo que hay bajo el ratón, en todos los televisores a la vez y en el mismo
   punto de cada imagen. Se enciende y se apaga con su botón, y vale para las pistas, los compilados y la
   vista previa. Su tamaño y su aumento son fijos respecto a la pantalla. */

import { crear } from "./comun.js";
import { limitar } from "./tiempo.js";

const AUMENTO = 3;
/* De la altura de la pantalla, o de su ancho si es más estrecha. */
const TAMANO = 0.45;

const zonas = [];
let activa = false;
/* Dónde se mira, en partes de lo que se ve de cada imagen. Es común: así se compara el mismo sitio. */
let punto = [0.5, 0.5];

/* `pantallas` es el selector de cada una dentro de la zona y `medios`, el de lo que se ve en ella. */
export function crearLente(zona, pantallas, medios) {
  zonas.push({ zona, pantallas, medios });
  zona.addEventListener("pointermove", (e) => {
    const pantalla = activa && e.target.closest(pantallas);
    const medio = pantalla && pantalla.querySelector(medios);
    const visto = medio && loQueSeVe(medio);
    if (!visto) return;
    punto = [(e.clientX - visto.x) / visto.ancho, (e.clientY - visto.y) / visto.alto].map((n) => limitar(n, 0, 1));
  });
}

/* Dónde está la imagen en la página, sin las bandas que deja al encajarla y contando con el pellizco. */
function loQueSeVe(medio) {
  const [w, h] = [medio.videoWidth || medio.naturalWidth, medio.videoHeight || medio.naturalHeight];
  const caja = medio.getBoundingClientRect();
  if (!w || !caja.width || (medio.readyState ?? 4) < 2) return null;
  const escala = Math.min(caja.width / w, caja.height / h);
  const [ancho, alto] = [w * escala, h * escala];
  return { x: caja.x + (caja.width - ancho) / 2, y: caja.y + (caja.height - alto) / 2, ancho, alto, escala, w, h };
}

function ampliar(pantalla, medio) {
  let lienzo = pantalla.querySelector(":scope > .lente");
  const visto = medio && getComputedStyle(medio).visibility !== "hidden" && loQueSeVe(medio);
  if (!visto) {
    if (lienzo) lienzo.hidden = true;
    return;
  }
  if (!lienzo) {
    lienzo = crear("canvas", { className: "lente" });
    pantalla.append(lienzo);
  }
  lienzo.hidden = false;
  const caja = pantalla.getBoundingClientRect();
  const lado = Math.round(TAMANO * Math.min(caja.width, caja.height));
  const [x, y] = [visto.x - caja.x + punto[0] * visto.ancho, visto.y - caja.y + punto[1] * visto.alto];
  // El recuadro nunca se sale de la pantalla; lo que enseña sigue siendo lo del punto.
  lienzo.style.width = lienzo.style.height = `${lado}px`;
  lienzo.style.left = `${limitar(x - lado / 2, 0, caja.width - lado)}px`;
  lienzo.style.top = `${limitar(y - lado / 2, 0, caja.height - lado)}px`;
  const pixeles = Math.round(lado * devicePixelRatio);
  if (lienzo.width !== pixeles) lienzo.width = lienzo.height = pixeles;
  const espejo = medio.classList.contains("espejo");
  const trozo = lado / AUMENTO / visto.escala;
  const u = espejo ? 1 - punto[0] : punto[0];
  const pincel = lienzo.getContext("2d");
  pincel.setTransform(espejo ? -1 : 1, 0, 0, 1, espejo ? pixeles : 0, 0);
  pincel.imageSmoothingQuality = "high";
  pincel.fillStyle = "#0c0d0c";
  pincel.fillRect(0, 0, pixeles, pixeles);
  pincel.drawImage(medio, u * visto.w - trozo / 2, punto[1] * visto.h - trozo / 2, trozo, trozo, 0, 0, pixeles, pixeles);
}

function dibujar() {
  if (!activa) return;
  for (const { zona, pantallas, medios } of zonas) {
    if (!zona.checkVisibility()) continue;
    for (const pantalla of zona.querySelectorAll(pantallas)) ampliar(pantalla, pantalla.querySelector(medios));
  }
  requestAnimationFrame(dibujar);
}

const botones = document.querySelectorAll("[data-lente]");
for (const boton of botones) {
  boton.onclick = () => {
    activa = !activa;
    for (const x of botones) x.ariaPressed = String(activa);
    document.body.toggleAttribute("data-mirando", activa);
    if (activa) dibujar();
    else for (const lienzo of document.querySelectorAll(".lente")) lienzo.remove();
  };
}
