/* Sacar un fotograma de un video, entero o recortado, y guardarlo como una imagen más del dataset.

   Lo que se ve lo manda el servidor, que es quien lo guardará: el mismo fotograma y al mismo tamaño,
   también de los videos que el navegador no sabe leer. */

import { $, avisar, crear, intentar, ocultarGlobo, pedir, utilidad } from "./comun.js";
import { limitar, minutos } from "./tiempo.js";

const MINIMO_PX = 16;
const imagen = $("fotograma-imagen");
const LADOS = ["no", "n", "ne", "e", "se", "s", "so", "o"];

let archivo = null;
/* Número del fotograma en su video. */
let numero = 0;
/* En píxeles del fotograma: { x0, y0, x1, y1 }. */
let zona = null;
let cargado = false;
let guardando = false;
let alGuardar = async () => {};

/* `guardado()` se llama cuando ya hay una imagen nueva. */
export function iniciarFotograma(guardado) {
  alGuardar = guardado;
}

/* `instante()` da el segundo del video que se está viendo. */
export const botonFotograma = (video, instante) => utilidad(
  "camara", "Extraer el fotograma que se está viendo", () => {
    document.dispatchEvent(new Event("detener"));
    abrir(video, instante());
  },
);

const fps = () => archivo.fps || 30;
const ultimo = () => Math.max(0, Math.ceil(archivo.duracion * fps()) - 1);
/* A mitad del fotograma: así un redondeo no lleva al de al lado. */
const milesimas = () => Math.round(1000 * Math.min((numero + 0.5) / fps(), archivo.duracion));

function abrir(video, t) {
  ocultarGlobo();
  archivo = video;
  zona = null;
  $("fotograma-nombre").textContent = video.ruta;
  imagen.removeAttribute("src");
  $("zona-recorte").hidden = true;
  $("fotograma").showModal();
  irA(Math.floor(t * fps() + 0.001));
}

function irA(n) {
  numero = limitar(n, 0, ultimo());
  cargado = false;
  // La dirección de la miniatura ya dice qué archivo es y con qué contenido.
  imagen.src = `${archivo.miniatura.replace("/miniatura/", "/fotograma/")}/${milesimas()}`;
  refrescar();
}

const entera = () => ({ x0: 0, y0: 0, x1: imagen.naturalWidth, y1: imagen.naturalHeight });
const estaEntera = () => Object.entries(entera()).every(([borde, valor]) => zona[borde] === valor);

imagen.onload = () => {
  cargado = true;
  // Al pasar a otro fotograma sigue el mismo recorte.
  zona ??= entera();
  $("hoja").style.setProperty("--razon", imagen.naturalWidth / imagen.naturalHeight);
  refrescar();
};
imagen.onerror = () => {
  if (!$("fotograma").open) return;
  $("fotograma-estado").textContent = "No se ha podido leer este fotograma: prueba con otro.";
};

function refrescar() {
  $("fotograma-reloj").textContent = `${minutos(numero / fps(), 2)} · fotograma ${numero + 1}`;
  $("fotograma-previo").disabled = guardando || numero === 0;
  $("fotograma-siguiente").disabled = guardando || numero === ultimo();
  $("fotograma-guardar").disabled = !cargado || guardando;
  $("fotograma-guardar").textContent = guardando ? "Guardando…" : "Guardar en Imágenes en espera";
  $("hoja").classList.toggle("cargando", !cargado);
  if (!cargado) $("fotograma-estado").textContent = "Cargando…";
  if (!zona) return;
  const [ancho, alto] = [imagen.naturalWidth, imagen.naturalHeight];
  if (cargado) {
    const resto = estaEntera() ? " · encuadre entero" : ` de ${ancho}×${alto}`;
    $("fotograma-estado").textContent = `${zona.x1 - zona.x0}×${zona.y1 - zona.y0}${resto}`;
    Object.assign($("zona-recorte").style, {
      left: `${(100 * zona.x0) / ancho}%`, top: `${(100 * zona.y0) / alto}%`,
      width: `${(100 * (zona.x1 - zona.x0)) / ancho}%`, height: `${(100 * (zona.y1 - zona.y0)) / alto}%`,
    });
  }
  $("zona-recorte").hidden = false;
  $("fotograma-entero").disabled = !cargado || estaEntera();
}

/* El recorte. Se traza uno nuevo desde cualquier punto de fuera; dentro se mueve, y los bordes lo ajustan. */

function puntoBajo(e) {
  const caja = $("hoja").getBoundingClientRect();
  return {
    x: limitar(Math.round(((e.clientX - caja.left) / caja.width) * imagen.naturalWidth), 0, imagen.naturalWidth),
    y: limitar(Math.round(((e.clientY - caja.top) / caja.height) * imagen.naturalHeight), 0, imagen.naturalHeight),
  };
}

/* De un borde fijo a otro que se mueve, sin bajar del mínimo ni salirse. */
function entre(fijo, movil, tope) {
  const largo = Math.max(MINIMO_PX, Math.abs(movil - fijo));
  const haciaAtras = movil < fijo ? fijo - largo >= 0 : fijo + largo > tope;
  return haciaAtras ? [fijo - largo, fijo] : [fijo, fijo + largo];
}

function mover(dx, dy, desde = zona) {
  const [ancho, alto] = [desde.x1 - desde.x0, desde.y1 - desde.y0];
  const x0 = limitar(desde.x0 + dx, 0, imagen.naturalWidth - ancho);
  const y0 = limitar(desde.y0 + dy, 0, imagen.naturalHeight - alto);
  zona = { x0, y0, x1: x0 + ancho, y1: y0 + alto };
  refrescar();
}

$("lamina").onpointerdown = (e) => {
  if (e.button || !cargado || guardando) return;
  e.preventDefault();
  const lado = e.target.dataset.lado ?? "";
  const dentro = e.target.closest("#zona-recorte") && !lado && !estaEntera();
  const partida = puntoBajo(e);
  const previa = zona;
  $("lamina").setPointerCapture(e.pointerId);
  $("zona-recorte").focus({ preventScroll: true });
  $("lamina").onpointermove = (ahora) => {
    const p = puntoBajo(ahora);
    if (dentro) {
      mover(p.x - partida.x, p.y - partida.y, previa);
      return;
    }
    if (!lado && Math.hypot(ahora.clientX - e.clientX, ahora.clientY - e.clientY) < 4) return;
    let { x0, y0, x1, y1 } = previa;
    // El borde contrario al que se agarra no se mueve; si no se agarra ninguno, es una esquina nueva.
    const fijoX = !lado ? partida.x : lado.endsWith("e") ? x0 : lado.endsWith("o") ? x1 : null;
    const fijoY = !lado ? partida.y : lado.startsWith("s") ? y0 : lado.startsWith("n") ? y1 : null;
    if (fijoX !== null) [x0, x1] = entre(fijoX, p.x, imagen.naturalWidth);
    if (fijoY !== null) [y0, y1] = entre(fijoY, p.y, imagen.naturalHeight);
    zona = { x0, y0, x1, y1 };
    refrescar();
  };
};
$("lamina").onpointerup = $("lamina").onpointercancel = () => { $("lamina").onpointermove = null; };

$("zona-recorte").append(...LADOS.map((lado) => {
  const asa = crear("i", { className: `tirador ${lado}` });
  asa.dataset.lado = lado;
  return asa;
}));
/* Sin ratón: las flechas mueven el recorte y, con Mayús, su esquina inferior derecha. */
$("zona-recorte").onkeydown = (e) => {
  const [dx, dy] = { ArrowLeft: [-8, 0], ArrowRight: [8, 0], ArrowUp: [0, -8], ArrowDown: [0, 8] }[e.key] ?? [];
  if (dx === undefined || !cargado || guardando) return;
  e.preventDefault();
  if (!e.shiftKey) {
    mover(dx, dy);
    return;
  }
  zona = {
    ...zona,
    x1: limitar(zona.x1 + dx, zona.x0 + MINIMO_PX, imagen.naturalWidth),
    y1: limitar(zona.y1 + dy, zona.y0 + MINIMO_PX, imagen.naturalHeight),
  };
  refrescar();
};

$("fotograma-previo").onclick = () => irA(numero - 1);
$("fotograma-siguiente").onclick = () => irA(numero + 1);
$("fotograma-entero").onclick = () => {
  zona = entera();
  refrescar();
};
$("fotograma-cancelar").onclick = () => $("fotograma").close();
$("fotograma").addEventListener("cancel", (e) => { if (guardando) e.preventDefault(); });
$("fotograma-guardar").onclick = () => intentar(async () => {
  guardando = true;
  refrescar();
  try {
    const { ruta } = await pedir("/api/fotogramas", {
      archivo: archivo.id, milesimas: milesimas(),
      zona: estaEntera() ? null : [zona.x0, zona.y0, zona.x1, zona.y1],
    });
    await alGuardar();
    avisar(`Fotograma guardado en «Imágenes en espera»: ${ruta}`);
  } finally {
    guardando = false;
    $("fotograma").close();
  }
});
