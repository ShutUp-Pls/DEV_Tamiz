/* Compilados: cada uno es una línea de tiempo partida en secciones, y cada sección lleva el color
   del grupo que ya la tiene. Lo rayado en rojo no lo tiene nadie más.

   Manda el video del compilado. Al lado se ve lo que cubre la sección: otro video, llevado al mismo
   instante, o una imagen. */

import { arrastrable } from "./arrastre.js";
import { botonCalculo, delGrupo } from "./calculo.js";
import { $, alDobleClic, crear, crearImagen, enLinea, ocultarGlobo, pedir, rotuloDeConversion,
  simbolo } from "./comun.js";
import { botonFotograma } from "./fotograma.js";
import { botonParecidos } from "./parecidos.js";
import { cerrarRecortes, pistaDeRecorte } from "./recortes.js";
import { crearLente } from "./lente.js";
import { crearLupa } from "./lupa.js";
import { crearVideo, soltarVideo } from "./reproductor.js";
import { elegible } from "./seleccion.js";
import { insignias, simbolosDe } from "./simbolos.js";
import { crearVentana, deslizador, limitar, minutos, ritmo, situar, ubicar } from "./tiempo.js";

const COLORES = 7;
const PACIENCIA_MS = 4000;
const DESVIO_LEVE = 0.04;
const DESVIO_GRAVE = 0.3;
const AUMENTO = 1.6;

let montajes = [];
let activo = null;
let guia = null;
let fallaLaGuia = false;
/* Las fuentes que ya están cargadas: la que se ve y la siguiente. Por id. */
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
/* Lo que mide cada pareja en lo que comparte, según lo va diciendo el servidor. */
const cotejos = new Map();

const lupa = crearLupa($("cine"), ".pantalla");
crearLente($("cine"), ".pantalla", ":scope > :is(video, img):not([hidden])");
const ventana = crearVentana({
  lienzo: $("lienzo"), marcas: $("marcas-compilado"), barra: $("desplazador"), zona: $("linea-compilado"),
  total: () => activo.total, posicion: () => posicion(),
  alMover() {
    $("alejar").disabled = $("ajustar").disabled = ventana.entera();
    $("acercar").disabled = ventana.enMinimo();
  },
});

const CLASES = { cubierta: "cubierta", hueco: "sin-cubrir", vacia: "vacia" };

const nombreDe = (ruta) => ruta.slice(ruta.lastIndexOf("/") + 1);
const esImagen = (f) => f.tipo === "imagen";
const partes = (n) => `${n} ${n === 1 ? "parte" : "partes"}`;

/* A, B, C… Con números, «1 · Grupo 2» se leería mal. */
const letra = (n) => (n > 26 ? letra(Math.floor((n - 1) / 26)) : "") + String.fromCharCode(65 + ((n - 1) % 26));

/* En los grupos fijos hay archivos sin relación: ahí la sección es del archivo, no del grupo. */
const claveDe = (f) => (f.grupo > 0 ? f.grupo : `archivo ${f.id}`);
const duenoDe = (f) => (f.grupo > 0 ? f.nombre : nombreDe(f.ruta));

export function abrirCompilados(datos, archivos, nuevasAcciones, mantener) {
  const previo = mantener ? activo?.id : null;
  const instante = previo ? posicion() : 0;
  if (!mantener) cerrarCompilados();
  acciones = nuevasAcciones;
  const porId = new Map(archivos.map((a) => [a.id, a]));
  // Primero los que están enteros en otros archivos, y después a los que menos les falta.
  montajes = datos.map((c) => preparar(c, porId.get(c.id)))
    .sort((a, b) => b.completo - a.completo || b.cubierto - a.cubierto);
  $("compilados").hidden = false;
  $("montajes").replaceChildren(...montajes.map(tarjeta));
  const elegido = montajes.find((c) => c.id === previo) ?? montajes[0];
  const vista = { ...ventana };
  ensenar(elegido);
  if (elegido.id !== previo) return;
  irA(instante);
  ventana.enmarcar(vista.origen, vista.largo);
}

/* Lleva a la parte de un compilado que cubre un archivo, aunque ahora la cubra otro. */
export function enfocarUso({ compilado, inicio }, fuente) {
  const c = montajes.find((x) => x.id === compilado);
  if (!c) return;
  if (activo !== c) ensenar(c);
  document.querySelector(`.montaje[data-compilado="${c.id}"]`).scrollIntoView({ block: "nearest" });
  irA(inicio + 0.02);
  ventana.asomar();
  const f = c.fuentes.find((x) => x.id === fuente);
  if (!f) return;
  pedida = f;
  const fila = $("capas").querySelector(`[data-fuente="${f.id}"]`);
  fila.scrollIntoView({ block: "center" });
  fila.classList.add("aqui");
  setTimeout(() => fila.classList.remove("aqui"), 2400);
}

export function cerrarCompilados() {
  ocultarGlobo();
  apagar();
  lupa.restablecer();
  cerrarRecortes();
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
  if (c.completo) return "Entero en otros archivos";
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
      insignias(archivo, acciones.irAUso)),
    barra, crear("small", { className: c.completo ? "entero" : "", textContent: estado(c) }));
  nodo.dataset.compilado = c.id;
  nodo.onclick = (e) => {
    if (e.target.closest("label, button") || e.ctrlKey || e.metaKey || e.shiftKey || activo === c) return;
    ensenar(c);
  };
  nodo.onkeydown = (e) => {
    if (e.target !== nodo || (e.key !== "Enter" && e.key !== " ")) return;
    e.preventDefault();
    if (activo !== c) ensenar(c);
  };
  arrastrable(nodo, archivo, acciones.trasladar, { orden: () => montajes.map((x) => x.archivo) });
  return elegible(nodo, archivo);
}

/* El compilado elegido */

function apagar() {
  tocando = false;
  pedida = hasta = buscado = null;
  alLado = undefined;
  if (guia) soltarVideo(guia);
  guia = null;
  for (const f of fuentesVivas.keys()) soltarFuente(f);
  $("cine").replaceChildren();
}

function ensenar(c) {
  apagar();
  if (activo?.id !== c.id) lupa.restablecer();
  activo = c;
  for (const nodo of $("montajes").children) {
    nodo.ariaPressed = String(Number(nodo.dataset.compilado) === c.id);
  }
  fallaLaGuia = false;
  const conversion = rotuloDeConversion();
  guia = crearVideo(c.id, () => { fallaLaGuia = true; }, conversion.mostrar);
  const izquierda = crear("figure", {},
    crear("div", { className: "pantalla", title: "Doble clic para abrirlo en tu reproductor" }, guia,
      crear("span", { className: "aviso" }), crear("div", { className: "insignias" }), conversion.nodo,
      crear("div", { className: "controles" }, botonCalculo(c.archivo, delCotejo))),
    crear("figcaption", { title: c.archivo.ruta }));
  alDobleClic(izquierda, () => acciones.abrirFuera(c.archivo));
  arrastrable(izquierda, c.archivo, acciones.trasladar);
  const derecha = crear("figure", { id: "fuente" },
    crear("div", { className: "pantalla", title: "Doble clic para abrirlo fuera del navegador" },
      crear("span", { className: "aviso" }), crear("div", { className: "insignias" }),
      crear("div", { className: "rotulos" })),
    crear("figcaption", {}));
  alDobleClic(derecha, () => { if (alLado) acciones.abrirFuera(alLado); });
  $("cine").replaceChildren(izquierda, derecha);

  $("resumen-compilado").textContent = estado(c);
  $("resumen-compilado").className = c.completo ? "entero" : "";
  $("hueco-previo").hidden = $("hueco-siguiente").hidden = $("leyenda-hueco").hidden = !c.huecos;
  $("regla-compilado").ariaValueMax = c.total.toFixed(1);
  $("capas").replaceChildren(tira(c), ...c.fuentes.map((f) => filaDeFuente(c, f)));
  $("pie-compilado").replaceChildren(pistaDeRecorte(c, {
    ubicar, colorear, posicion, irA, ventana: () => ventana, 
    crearClips: acciones.crearClips, montar: acciones.montar,
    reproducir: (inicio, fin) => reproducir(inicio, fin, null), clase: (s) => CLASES[s.clase],
    letra: (s) => (s.fuente ? letra(s.fuente.numero) : ""), describir: (s) => `${rotulo(s)} · ${cuando(s)}`,
  }));
  ventana.enmarcar(0, c.total);
  $("linea-compilado").scrollTop = 0;
  actualizar();
  if (!latiendo) {
    latiendo = true;
    requestAnimationFrame(latir);
  }
}

const cuando = (s) => `${minutos(s.inicio)} – ${minutos(s.fin)}`;
const rotulo = (s) => ({
  cubierta: s.fuente && `${letra(s.fuente.numero)} · ${duenoDe(s.fuente)}`, hueco: "Sin cubrir", vacia: "Sin imagen",
})[s.clase];

function tira(c) {
  const secciones = c.secciones.map((s) => {
    const texto = rotulo(s);
    const nodo = crear("button", {
      className: `seccion ${CLASES[s.clase]}`, title: `${texto} · ${cuando(s)}\nPulsa para reproducir esta parte`,
      onclick: () => reproducir(s.inicio, s.fin, s.fuente),
    }, crear("img", { src: s.miniatura, alt: "", loading: "lazy" }), crear("span", { textContent: texto }));
    return colorear(ubicar(nodo, s.inicio, s.fin), s.fuente);
  });
  return crear("div", { className: "carril tira" },
    crear("div", { className: "cabeza" },
      crear("span", { className: "nombre", textContent: "Secciones del compilado" }),
      crear("div", { className: "controles" }, botonFotograma(c.archivo, posicion), botonParecidos(c.archivo)),
      crear("small", { textContent: "Pulsa una para verla junto a su fuente" })),
    crear("div", { className: "via" }, ...secciones));
}

function filaDeFuente(c, f) {
  const ir = crear("button", {
    className: "ir", textContent: duenoDe(f), title: `Abrir ${f.nombre}`, onclick: () => acciones.irA(f.grupo),
  });
  const trozos = f.tramos.map((x) => colorear(ubicar(crear("button", {
    className: "clip", title: `${nombreDe(f.ruta)} · ${cuando(x)}\nPulsa para comparar esta parte`,
    ariaLabel: `Comparar con ${f.ruta} de ${minutos(x.inicio)} a ${minutos(x.fin)}`,
    onclick: () => reproducir(x.inicio, x.fin, f),
  }), x.inicio, x.fin), f));
  const nodo = crear("div", { className: "carril" },
    crear("div", { className: "cabeza", title: f.ruta },
      crear("span", { className: "nombre" }, colorear(crear("i", { className: "chapa", textContent: letra(f.numero) }), f), ir),
      crear("div", { className: "controles" },
        insignias(f, acciones.irAUso, f.usos.filter((u) => u.compilado !== c.id)),
        ...(esImagen(f) ? [] : [botonFotograma(f, () => instanteEn(tramoEn(f, posicion()), posicion()))]),
        botonCalculo(f)),
      crear("small", {
        textContent: `${nombreDe(f.ruta)} · ${esImagen(f) ? "imagen fija, " : ""}cubre ${minutos(f.segundos)}`,
      })),
    crear("div", { className: "via" }, ...trozos));
  nodo.dataset.fuente = f.id;
  return nodo;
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
    const viva = { fallo: false, video: null, conversion: rotuloDeConversion() };
    if (!esImagen(f)) viva.video = crearVideo(f.id, () => { viva.fallo = true; }, viva.conversion.mostrar);
    viva.medio = viva.video ?? crearImagen(f);
    viva.medio.classList.toggle("espejo", f.espejo);
    fuentesVivas.set(f.id, viva);
    $("fuente").querySelector(".pantalla").prepend(viva.medio);
  }
  return fuentesVivas.get(f.id);
}

function soltarFuente(id) {
  const { video, medio } = fuentesVivas.get(id);
  if (video) soltarVideo(video);
  medio.remove();
  fuentesVivas.delete(id);
}

/* El instante de la fuente que corresponde al `t` del compilado. En una imagen, siempre el mismo. */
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
  for (const [id, { medio }] of fuentesVivas) medio.hidden = id !== f?.id;
  const [pieIzquierdo, pieDerecho] = $("cine").querySelectorAll("figcaption");
  const nombre = nombreDe(activo.archivo.ruta);
  pieIzquierdo.textContent = `${nombre} · ${enLinea(activo.cifras)}`;
  pieDerecho.textContent = f ? `${duenoDe(f)} · ${enLinea(f.cifras)}` : "";
  pieDerecho.title = f?.ruta ?? "";
  $("fuente").querySelector(".rotulos").replaceChildren(...(f ? [fuentesVivas.get(f.id).conversion.nodo,
    crear("div", { className: "controles" }, botonCalculo(f, delCotejo))] : []));
  comparar(f);
  colorear($("fuente"), f);
  $("fuente").className = f ? "con-fuente" : CLASES[s.clase];
  for (const fila of $("capas").children) {
    fila.classList.toggle("a-la-vista", !!f && Number(fila.dataset.fuente) === f.id);
  }
}

/* Las cifras de los dos en lo que comparten. Se piden una vez por pareja, porque hay que abrir los videos. */
function cotejar(f) {
  // Por su contenido: al recortar un video sobre sí mismo sigue siendo el mismo archivo.
  const clave = `${activo.archivo.miniatura} ${f.miniatura}`;
  if (!cotejos.has(clave)) {
    cotejos.set(clave, pedir(`/api/compilados/${activo.id}/cotejo/${f.id}`).catch((error) => {
      cotejos.delete(clave);
      return { aviso: error.message, compilado: null, fuente: null };
    }));
  }
  return cotejos.get(clave);
}

/* Lo que explica la tarjeta de uno de los dos. Si no se han podido comparar, o no hay fuente, lo suyo. */
async function delCotejo(id) {
  const { compilado, fuente } = alLado ? await cotejar(alLado) : {};
  return [compilado, fuente].find((lado) => lado?.id === id) ?? delGrupo(id);
}

/* Aquí los símbolos no hablan del grupo: dicen en qué destaca cada uno frente al otro. */
async function comparar(f) {
  const [delCompilado, deLaFuente] = $("cine").querySelectorAll(".insignias");
  delCompilado.replaceChildren();
  deLaFuente.replaceChildren();
  if (!f) return;
  const { aviso, compilado, fuente } = await cotejar(f);
  if (alLado !== f || !deLaFuente.isConnected || deLaFuente.children.length || delCompilado.children.length) return;
  for (const [sitio, lado] of [[delCompilado, compilado], [deLaFuente, fuente]]) {
    if (lado) sitio.append(...simbolosDe({ ...lado, cifras: lado.cuadro }, delCotejo));
  }
  if (aviso) deLaFuente.append(simbolo("duda", aviso));
}

function avisoDe(f, s) {
  if (f) return fuentesVivas.get(f.id).fallo ? "no se ha podido leer este video" : "";
  if (s.clase === "vacia") return "Pantalla sin imagen: no hace falta cubrirla";
  const otros = s.otros.map(nombreDe).join(", ");
  return `Ningún archivo tiene esta parte${otros ? `. También sale en ${otros}` : ""}`;
}

/* Pone todo de acuerdo con el instante. Devuelve la fuente que toca y dónde. */
function actualizar() {
  const t = posicion();
  const s = seccionEn(t);
  const f = pedida ?? s.fuente;
  const siguiente = activo.secciones[activo.secciones.indexOf(s) + 1]?.fuente ?? null;
  if (f) sintonizar(f);
  if (siguiente) sintonizar(siguiente);
  for (const id of fuentesVivas.keys()) if (id !== f?.id && id !== siguiente?.id) soltarFuente(id);
  rotular(f, s);
  if (siguiente && siguiente !== f) {
    const { video, medio } = fuentesVivas.get(siguiente.id);
    medio.hidden = true;
    if (video) {
      if (!video.paused) video.pause();
      llevar(video, instanteEn(tramoEn(siguiente, s.fin), s.fin), 0.1);
    }
  }
  const [izquierdo, derecho] = $("cine").querySelectorAll(".aviso");
  izquierdo.textContent = fallaLaGuia ? "no se ha podido leer este video" : "";
  derecho.textContent = avisoDe(f, s);
  if (tocando) ventana.asomar();
  ubicar($("cursor-compilado"), t, t);
  $("reloj-compilado").textContent = `${minutos(t)} / ${minutos(activo.total)}`;
  $("regla-compilado").ariaValueNow = t.toFixed(1);
  $("regla-compilado").ariaValueText = minutos(t);
  $("tocar-compilado").textContent = tocando ? "Pausar" : "Reproducir";
  return { t, f };
}

/* Se espera a la fuente para empezar a la vez, pero no indefinidamente. */
function lista(viva, ahora) {
  if (!viva?.video || viva.fallo || (viva.video.readyState >= 3 && !viva.video.seeking)) {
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
  if (!viva?.video) return;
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
deslizador($("regla-compilado"), {
  total: () => activo.total, posicion, ventana: () => ventana,
  irA: (t) => {
    irA(t);
    ventana.asomar();
  },
});
$("acercar").onclick = () => ventana.acercar(AUMENTO);
$("alejar").onclick = () => ventana.acercar(1 / AUMENTO);
$("ajustar").onclick = () => ventana.enmarcar(0, activo.total);
document.addEventListener("visibilitychange", () => { if (document.hidden) detener(); });
document.addEventListener("detener", detener);

function detener() {
  tocando = false;
  guia?.pause();
  for (const { video } of fuentesVivas.values()) video?.pause();
}
