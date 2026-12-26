/* Compilados: cada uno es una línea de tiempo partida en secciones, y cada sección lleva el color
   del grupo que ya la tiene. Lo rayado en rojo no lo tiene nadie: mientras quede algo, no sobra.

   Manda el video del compilado. Al lado se ve el que cubre la sección, llevado al mismo instante. */

import { arrastrable } from "./arrastre.js";
import { botonCalculo } from "./calculo.js";
import { $, alDobleClic, crear, enLinea, equis, estrella, ocultarGlobo, reflejable } from "./comun.js";
import { crearVideo, deslizador, limitar, marcasDeRegla, minutos, ritmo, situar, soltarVideo } from "./tiempo.js";

const COLORES = 7;
const PACIENCIA_MS = 4000;
const DESVIO_LEVE = 0.04;
const DESVIO_GRAVE = 0.3;

let montajes = [];
let activo = null;
let guia = null;
let fallaLaGuia = false;
/* Los videos de las fuentes: el que se ve y el siguiente, ya cargado. Por id. */
const fuentesVivas = new Map();
let alLado;
/* La fuente que alguien pidió ver, aunque otra sea la principal de esa sección. */
let pedida = null;
let hasta = null;
let buscado = null;
let tocando = false;
let esperando = 0;
let latiendo = false;
let acciones = {};

const CLASES = { cubierta: "cubierta", hueco: "sin-cubrir", vacia: "vacia" };

const nombreDe = (ruta) => ruta.slice(ruta.lastIndexOf("/") + 1);
const partes = (n) => `${n} ${n === 1 ? "parte" : "partes"}`;

/* A, B, C… Con números, «1 · Grupo 2» se leería mal. */
const letra = (n) => (n > 26 ? letra(Math.floor((n - 1) / 26)) : "") + String.fromCharCode(65 + ((n - 1) % 26));

/* En los grupos fijos hay videos sin relación: ahí la sección es del video, no del grupo. */
const claveDe = (f) => (f.grupo > 0 ? f.grupo : `video ${f.id}`);
const duenoDe = (f) => (f.grupo > 0 ? f.nombre : nombreDe(f.ruta));

export function abrirCompilados(datos, archivos, nuevasAcciones, mantener) {
  const previo = mantener ? activo?.id : null;
  const instante = previo ? posicion() : 0;
  if (!mantener) cerrarCompilados();
  acciones = nuevasAcciones;
  const porId = new Map(archivos.map((a) => [a.id, a]));
  // Primero lo que ya se puede disolver, y después lo que menos le falta.
  montajes = datos.map((c) => preparar(c, porId.get(c.id)))
    .sort((a, b) => b.completo - a.completo || b.cubierto - a.cubierto);
  $("compilados").hidden = false;
  $("montajes").replaceChildren(...montajes.map(tarjeta));
  const elegido = montajes.find((c) => c.id === previo) ?? montajes[0];
  ensenar(elegido);
  if (elegido.id === previo) irA(instante);
}

export function cerrarCompilados() {
  ocultarGlobo();
  apagar();
  montajes = [];
  activo = null;
  $("montajes").replaceChildren();
  $("compilados").hidden = true;
}

function preparar(c, archivo) {
  const numeros = new Map();
  for (const f of c.fuentes) {
    if (!numeros.has(claveDe(f))) numeros.set(claveDe(f), numeros.size + 1);
    f.numero = numeros.get(claveDe(f));
  }
  const porId = new Map(c.fuentes.map((f) => [f.id, f]));
  const secciones = c.secciones.map((s) => ({ ...s, fuente: porId.get(s.fuente) ?? null }));
  return { ...c, secciones, archivo, total: secciones.at(-1).fin };
}

/* Pasado el último color, gris: repetir uno diría que son el mismo grupo. La letra los distingue. */
function colorear(nodo, fuente) {
  if (fuente) {
    const color = fuente.numero <= COLORES ? `--serie-${fuente.numero}` : "--tenue";
    nodo.style.setProperty("--color", `var(${color})`);
  }
  return nodo;
}

function estado(c) {
  if (c.completo) return "Entero en otros videos: se puede disolver";
  // Nunca «100 %» si falta algo, por poco que sea.
  const parte = Math.min(99, Math.round(100 * c.cubierto));
  return `Cubierto el ${parte} % · faltan ${minutos(c.falta)} en ${partes(c.huecos)}`;
}

/* Lista de compilados del grupo */

function tarjeta(c) {
  const { archivo } = c;
  const barra = crear("div", { className: "barra" }, ...c.secciones.map((s) => situar(
    colorear(crear("i", { className: CLASES[s.clase] }), s.fuente), s.inicio, s.fin, 0, c.total)));
  const nodo = crear("div", { className: "montaje", role: "button", tabIndex: 0, title: archivo.ruta },
    crear("div", { className: "fila" },
      crear("span", { className: "nombre", textContent: nombreDe(archivo.ruta) }),
      crear("div", { className: "controles" }, ...estrella(archivo), equis(archivo, acciones.decidir))),
    barra, crear("small", { className: c.completo ? "entero" : "", textContent: estado(c) }));
  nodo.dataset.compilado = c.id;
  nodo.onclick = (e) => { if (!e.target.closest("label") && activo !== c) ensenar(c); };
  nodo.onkeydown = (e) => {
    if (e.target !== nodo || (e.key !== "Enter" && e.key !== " ")) return;
    e.preventDefault();
    if (activo !== c) ensenar(c);
  };
  arrastrable(nodo, archivo, acciones.trasladar);
  return reflejable(nodo, archivo);
}

/* El compilado elegido */

function apagar() {
  tocando = false;
  pedida = hasta = buscado = null;
  alLado = undefined;
  if (guia) soltarVideo(guia);
  guia = null;
  for (const v of fuentesVivas.values()) soltarVideo(v.video);
  fuentesVivas.clear();
  $("cine").replaceChildren();
}

function ensenar(c) {
  apagar();
  activo = c;
  for (const nodo of $("montajes").children) {
    nodo.ariaPressed = String(Number(nodo.dataset.compilado) === c.id);
  }
  fallaLaGuia = false;
  guia = crearVideo(c.id, () => { fallaLaGuia = true; });
  const izquierda = crear("figure", {},
    crear("div", { className: "pantalla", title: "Doble clic para abrirlo en tu reproductor" }, guia,
      crear("span", { className: "aviso" }),
      crear("div", { className: "controles" }, equis(c.archivo, acciones.decidir))),
    crear("figcaption", { title: c.archivo.ruta }));
  alDobleClic(izquierda, () => acciones.abrirFuera(c.archivo));
  arrastrable(izquierda, c.archivo, acciones.trasladar);
  const derecha = crear("figure", { id: "fuente" },
    crear("div", { className: "pantalla", title: "Doble clic para abrirlo en tu reproductor" },
      crear("span", { className: "aviso" }), crear("div", { className: "rotulos" })),
    crear("figcaption", {}));
  alDobleClic(derecha, () => { if (alLado) acciones.abrirFuera(alLado); });
  $("cine").replaceChildren(reflejable(izquierda, c.archivo), derecha);

  $("resumen-compilado").textContent = estado(c);
  $("resumen-compilado").className = c.completo ? "entero" : "";
  $("hueco-previo").hidden = $("hueco-siguiente").hidden = $("leyenda-hueco").hidden = !c.huecos;
  $("regla-compilado").replaceChildren(crear("div", { className: "marcas" }, ...marcasDeRegla(c.total)));
  $("regla-compilado").ariaValueMax = c.total.toFixed(1);
  $("capas").replaceChildren(tira(c), ...c.fuentes.map((f) => filaDeFuente(c, f)), ...filaDeHuecos(c));
  $("linea-compilado").scrollTop = 0;
  actualizar();
  if (!latiendo) {
    latiendo = true;
    requestAnimationFrame(latir);
  }
}

const cuando = (s) => `${minutos(s.inicio)} – ${minutos(s.fin)}`;

function tira(c) {
  const secciones = c.secciones.map((s) => {
    const texto = { cubierta: s.fuente && `${letra(s.fuente.numero)} · ${duenoDe(s.fuente)}`, hueco: "Sin cubrir",
      vacia: "Sin imagen" }[s.clase];
    const nodo = crear("button", {
      className: `seccion ${CLASES[s.clase]}`, title: `${texto} · ${cuando(s)}\nPulsa para reproducir esta parte`,
      onclick: () => reproducir(s.inicio, s.fin, s.fuente),
    }, crear("img", { src: s.miniatura, alt: "", loading: "lazy" }), crear("span", { textContent: texto }));
    return colorear(situar(nodo, s.inicio, s.fin, 0, c.total), s.fuente);
  });
  return crear("div", { className: "carril tira" },
    crear("div", { className: "cabeza" },
      crear("span", { className: "nombre", textContent: "Secciones del compilado" }),
      crear("small", { textContent: "Pulsa una para verla junto a su fuente" })),
    crear("div", { className: "via" }, ...secciones));
}

function filaDeFuente(c, f) {
  const ir = crear("button", {
    className: "ir", textContent: duenoDe(f), title: `Abrir ${f.nombre}`, onclick: () => acciones.irA(f.grupo),
  });
  const trozos = f.tramos.map((x) => colorear(situar(crear("button", {
    className: "clip", title: `${nombreDe(f.ruta)} · ${cuando(x)}\nPulsa para comparar esta parte`,
    ariaLabel: `Comparar con ${f.ruta} de ${minutos(x.inicio)} a ${minutos(x.fin)}`,
    onclick: () => reproducir(x.inicio, x.fin, f),
  }), x.inicio, x.fin, 0, c.total), f));
  const nodo = crear("div", { className: "carril" },
    crear("div", { className: "cabeza", title: f.ruta },
      crear("span", { className: "nombre" }, colorear(crear("i", { className: "chapa", textContent: letra(f.numero) }), f), ir),
      crear("div", { className: "controles" }, ...estrella(f), botonCalculo(f)),
      crear("small", { textContent: `${nombreDe(f.ruta)} · cubre ${minutos(f.segundos)}` })),
    crear("div", { className: "via" }, ...trozos));
  nodo.dataset.fuente = f.id;
  return nodo;
}

function filaDeHuecos(c) {
  if (!c.huecos) return [];
  const trozos = c.secciones.filter((s) => s.clase === "hueco").map((s) => situar(crear("button", {
    className: "clip sin-cubrir", title: `Sin cubrir · ${cuando(s)}\nPulsa para reproducirla`,
    ariaLabel: `Reproducir la parte sin cubrir de ${cuando(s)}`,
    onclick: () => reproducir(s.inicio, s.fin, null),
  }), s.inicio, s.fin, 0, c.total));
  return [crear("div", { className: "carril" },
    crear("div", { className: "cabeza" },
      crear("span", { className: "nombre menor", textContent: "Sin cubrir" }),
      crear("small", { textContent: `${minutos(c.falta)} en ${partes(c.huecos)}` })),
    crear("div", { className: "via" }, ...trozos))];
}

/* Reproducción */

const posicion = () => buscado ?? guia?.currentTime ?? 0;
const seccionEn = (t) => activo.secciones.find((s) => t < s.fin) ?? activo.secciones.at(-1);

function irA(t) {
  buscado = limitar(t, 0, activo.total - 0.05);
  pedida = hasta = null;
}

function reproducir(inicio, fin, fuente) {
  irA(inicio + 0.02);
  pedida = fuente;
  hasta = fin;
  tocando = true;
}

function alternar() {
  if (!tocando && posicion() >= activo.total - 0.1) irA(0);
  if (!tocando) pedida = hasta = null;
  tocando = !tocando;
}

function saltarHueco(sentido) {
  const huecos = activo.secciones.filter((s) => s.clase === "hueco");
  const t = posicion();
  const destino = sentido > 0 ? huecos.find((s) => s.inicio > t + 0.1) ?? huecos[0]
    : huecos.findLast((s) => s.fin < t) ?? huecos.at(-1);
  reproducir(destino.inicio, destino.fin, null);
}

function sintonizar(f) {
  if (!fuentesVivas.has(f.id)) {
    const viva = { fallo: false, video: null };
    viva.video = crearVideo(f.id, () => { viva.fallo = true; });
    viva.video.classList.toggle("espejo", f.espejo);
    fuentesVivas.set(f.id, viva);
    $("fuente").querySelector(".pantalla").prepend(viva.video);
  }
  return fuentesVivas.get(f.id);
}

/* El instante de la fuente que corresponde al `t` del compilado. */
function tramoEn(f, t) {
  const lejos = (x) => Math.max(x.inicio - t, t - x.fin, 0);
  return f.tramos.reduce((a, b) => (lejos(b) < lejos(a) ? b : a));
}
const instanteEn = (x, t) => x.desde + (limitar(t, x.inicio, x.fin) - x.inicio) * ritmo(x);

function llevar(video, instante, margen) {
  const destino = Math.min(instante, Math.max(0, (video.duration || Infinity) - 0.05));
  if (video.readyState >= 1 && !video.seeking && Math.abs(video.currentTime - destino) > margen) {
    video.currentTime = destino;
  }
}

function rotular(f, s) {
  const cambia = f !== alLado || (!f && s.inicio !== Number($("fuente").dataset.seccion));
  if (!cambia) return;
  alLado = f;
  $("fuente").dataset.seccion = s.inicio;
  ocultarGlobo();
  for (const [id, { video }] of fuentesVivas) video.hidden = id !== f?.id;
  const [pieIzquierdo, pieDerecho] = $("cine").querySelectorAll("figcaption");
  const nombre = nombreDe(activo.archivo.ruta);
  const cifras = f?.cifrasDelCompilado ?? activo.archivo.cifras.filter(
    (c) => ["resolucion", "fps", "bitrate"].includes(c.clave)).map((c) => ({ ...c, marca: null }));
  pieIzquierdo.replaceChildren(`${nombre} · `, ...enLinea(cifras));
  pieDerecho.replaceChildren(...(f ? [`${duenoDe(f)} · `, ...enLinea(f.cifras)] : []));
  pieDerecho.title = f?.ruta ?? "";
  $("fuente").querySelector(".rotulos").replaceChildren(...(f ? [...estrella(f),
    crear("div", { className: "controles" }, botonCalculo(f))] : []));
  colorear($("fuente"), f);
  $("fuente").className = f ? "con-fuente" : CLASES[s.clase];
  for (const fila of $("capas").children) {
    fila.classList.toggle("a-la-vista", !!f && Number(fila.dataset.fuente) === f.id);
  }
}

function avisoDe(f, s) {
  if (f) return fuentesVivas.get(f.id)?.fallo ? "el navegador no puede reproducirlo" : "";
  if (s.clase === "vacia") return "Pantalla sin imagen: no hace falta cubrirla";
  const otros = s.otros.map(nombreDe).join(", ");
  return `Ningún video tiene esta parte${otros ? `. También sale en ${otros}` : ""}`;
}

/* Pone todo de acuerdo con el instante. Devuelve la fuente que toca y dónde. */
function actualizar() {
  const t = posicion();
  const s = seccionEn(t);
  const f = pedida ?? s.fuente;
  const siguiente = activo.secciones[activo.secciones.indexOf(s) + 1]?.fuente ?? null;
  if (f) sintonizar(f);
  if (siguiente) sintonizar(siguiente);
  for (const [id, { video }] of fuentesVivas) {
    if (id === f?.id || id === siguiente?.id) continue;
    soltarVideo(video);
    video.remove();
    fuentesVivas.delete(id);
  }
  rotular(f, s);
  if (siguiente && siguiente !== f) {
    const { video } = fuentesVivas.get(siguiente.id);
    video.hidden = true;
    if (!video.paused) video.pause();
    llevar(video, instanteEn(tramoEn(siguiente, s.fin), s.fin), 0.1);
  }
  const [izquierdo, derecho] = $("cine").querySelectorAll(".aviso");
  izquierdo.textContent = fallaLaGuia ? "el navegador no puede reproducirlo" : "";
  derecho.textContent = avisoDe(f, s);
  $("cursor-compilado").style.left = `${(100 * t) / activo.total}%`;
  $("reloj-compilado").textContent = `${minutos(t)} / ${minutos(activo.total)}`;
  $("regla-compilado").ariaValueNow = t.toFixed(1);
  $("regla-compilado").ariaValueText = minutos(t);
  $("tocar-compilado").textContent = tocando ? "Pausar" : "Reproducir";
  return { t, f };
}

/* Se espera a la fuente para empezar a la vez, pero no indefinidamente. */
function lista(viva, ahora) {
  if (!viva || viva.fallo || (viva.video.readyState >= 3 && !viva.video.seeking)) {
    esperando = 0;
    return true;
  }
  esperando ||= ahora;
  return ahora - esperando > PACIENCIA_MS;
}

function latir(ahora) {
  latiendo = !!activo;
  if (!latiendo) return;
  requestAnimationFrame(latir);
  if (buscado !== null && guia.readyState >= 1 && !guia.seeking) {
    if (Math.abs(guia.currentTime - buscado) < 0.05) buscado = null;
    else guia.currentTime = buscado;
  }
  const tope = hasta ?? activo.total;
  if (tocando && buscado === null && (guia.ended || guia.currentTime >= tope - 0.03)) {
    tocando = false;
    // Un paso atrás: en el borde ya sería la sección siguiente.
    if (hasta !== null) [buscado, hasta] = [Math.max(0, hasta - 0.05), null];
  }
  if (fallaLaGuia) tocando = false;
  const { t, f } = actualizar();
  const viva = f && fuentesVivas.get(f.id);
  const listos = lista(viva, ahora) && buscado === null;
  if (tocando && listos) {
    if (guia.paused) guia.play().catch(() => {});
  } else if (!guia.paused) guia.pause();
  if (!viva) return;
  const { video } = viva;
  const x = tramoEn(f, t);
  const debido = instanteEn(x, t);
  if (!tocando || !listos || t < x.inicio || t > x.fin) {
    if (!video.paused) video.pause();
    llevar(video, debido, tocando ? DESVIO_GRAVE : 0.02);
    return;
  }
  llevar(video, debido, DESVIO_GRAVE);
  const error = debido - video.currentTime;
  const correccion = Math.abs(error) > DESVIO_LEVE ? limitar(error, -0.15, 0.15) : 0;
  video.playbackRate = limitar(ritmo(x) * (1 + correccion), 0.25, 4);
  if (video.paused && !video.ended) video.play().catch(() => {});
}

$("tocar-compilado").onclick = alternar;
$("hueco-previo").onclick = () => saltarHueco(-1);
$("hueco-siguiente").onclick = () => saltarHueco(1);
deslizador($("regla-compilado"), { total: () => activo.total, posicion, irA });
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) return;
  tocando = false;
  guia?.pause();
  for (const { video } of fuentesVivas.values()) video.pause();
});
