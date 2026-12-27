/* Compilados: cada uno es una línea de tiempo partida en secciones, y cada sección lleva el color
   del grupo que ya la tiene. Lo rayado en rojo no lo tiene nadie: mientras quede algo, no sobra.

   Manda el video del compilado. Al lado se ve lo que cubre la sección: otro video, llevado al mismo
   instante, o una imagen. */

import { arrastrable } from "./arrastre.js";
import { botonCalculo } from "./calculo.js";
import { $, alDobleClic, crear, crearImagen, enLinea, equis, insignias, ocultarGlobo, pedir, reflejable,
  rotuloDeConversion, simbolo } from "./comun.js";
import { botonFotograma } from "./fotograma.js";
import { botonParecidos } from "./parecidos.js";
import { cerrarRecortes, pistaDeRecorte } from "./recortes.js";
import { crearVideo, soltarVideo } from "./reproductor.js";
import { elegible } from "./seleccion.js";
import { deslizador, limitar, marcasDeRegla, minutos, ritmo, situar } from "./tiempo.js";

const COLORES = 7;
const PACIENCIA_MS = 4000;
const DESVIO_LEVE = 0.04;
const DESVIO_GRAVE = 0.3;
const VENTANA_MINIMA_S = 2;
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
/* El trozo del compilado que ocupa el ancho de la línea. Entero, salvo que se acerque. */
let ventana = { origen: 0, largo: 1 };
/* Con cuál se quedaría Tamiz en cada pareja, según lo va diciendo el servidor. */
const cotejos = new Map();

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
  // Primero lo que ya se puede disolver, y después lo que menos le falta.
  montajes = datos.map((c) => preparar(c, porId.get(c.id)))
    .sort((a, b) => b.completo - a.completo || b.cubierto - a.cubierto);
  $("compilados").hidden = false;
  $("montajes").replaceChildren(...montajes.map(tarjeta));
  const elegido = montajes.find((c) => c.id === previo) ?? montajes[0];
  const vista = ventana;
  ensenar(elegido);
  if (elegido.id !== previo) return;
  irA(instante);
  enmarcar(vista.origen, vista.largo);
}

/* Lleva a la parte de un compilado que cubre un archivo, aunque ahora la cubra otro. */
export function enfocarUso({ compilado, inicio }, fuente) {
  const c = montajes.find((x) => x.id === compilado);
  if (!c) return;
  if (activo !== c) ensenar(c);
  document.querySelector(`.montaje[data-compilado="${c.id}"]`).scrollIntoView({ block: "nearest" });
  irA(inicio + 0.02);
  asomar();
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
  if (c.completo) return "Entero en otros archivos: se puede disolver";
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
      crear("div", { className: "controles" }, insignias(archivo, acciones.irAUso),
        equis(archivo, acciones.decidir))),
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
  return elegible(reflejable(nodo, archivo), archivo);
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
  activo = c;
  for (const nodo of $("montajes").children) {
    nodo.ariaPressed = String(Number(nodo.dataset.compilado) === c.id);
  }
  fallaLaGuia = false;
  const conversion = rotuloDeConversion();
  guia = crearVideo(c.id, () => { fallaLaGuia = true; }, conversion.mostrar);
  const izquierda = crear("figure", {},
    crear("div", { className: "pantalla", title: "Doble clic para abrirlo en tu reproductor" }, guia,
      crear("span", { className: "aviso" }), crear("div", { className: "veredicto" }), conversion.nodo,
      crear("div", { className: "controles" }, equis(c.archivo, acciones.decidir))),
    crear("figcaption", { title: c.archivo.ruta }));
  alDobleClic(izquierda, () => acciones.abrirFuera(c.archivo));
  arrastrable(izquierda, c.archivo, acciones.trasladar);
  const derecha = crear("figure", { id: "fuente" },
    crear("div", { className: "pantalla", title: "Doble clic para abrirlo fuera del navegador" },
      crear("span", { className: "aviso" }), crear("div", { className: "veredicto" }),
      crear("div", { className: "rotulos" })),
    crear("figcaption", {}));
  alDobleClic(derecha, () => { if (alLado) acciones.abrirFuera(alLado); });
  $("cine").replaceChildren(reflejable(izquierda, c.archivo), derecha);

  $("resumen-compilado").textContent = estado(c);
  $("resumen-compilado").className = c.completo ? "entero" : "";
  $("hueco-previo").hidden = $("hueco-siguiente").hidden = $("leyenda-hueco").hidden = !c.huecos;
  $("regla-compilado").ariaValueMax = c.total.toFixed(1);
  $("capas").replaceChildren(tira(c), ...c.fuentes.map((f) => filaDeFuente(c, f)));
  $("pie-compilado").replaceChildren(pistaDeRecorte(c, {
    ubicar, colorear, posicion, irA, ventana: () => ventana, crearClips: acciones.crearClips, quitarPartes: acciones.quitarPartes,
    reproducir: (inicio, fin) => reproducir(inicio, fin, null), clase: (s) => CLASES[s.clase],
    letra: (s) => (s.fuente ? letra(s.fuente.numero) : ""), describir: (s) => `${rotulo(s)} · ${cuando(s)}`,
  }));
  enmarcar(0, c.total);
  $("linea-compilado").scrollTop = 0;
  actualizar();
  if (!latiendo) {
    latiendo = true;
    requestAnimationFrame(latir);
  }
}

/* Acercar y desplazar la línea. Cada pieza guarda sus segundos y CSS la coloca según la ventana. */

function ubicar(nodo, inicio, fin) {
  nodo.classList.add("ubicado");
  nodo.style.setProperty("--a", inicio);
  nodo.style.setProperty("--b", fin);
  return nodo;
}

function enmarcar(origen, largo) {
  const total = activo.total;
  ventana.largo = limitar(largo, Math.min(VENTANA_MINIMA_S, total), total);
  ventana = { largo: ventana.largo, origen: limitar(origen, 0, total - ventana.largo) };
  $("lienzo").style.setProperty("--origen", ventana.origen);
  $("lienzo").style.setProperty("--largo", ventana.largo);
  $("regla-compilado").replaceChildren(
    crear("div", { className: "marcas" }, ...marcasDeRegla(ventana.largo, ventana.origen)));
  const entera = ventana.largo > total - 0.01;
  $("alejar").disabled = $("ajustar").disabled = entera;
  $("acercar").disabled = ventana.largo <= VENTANA_MINIMA_S;
  const barra = $("desplazador");
  barra.hidden = entera;
  barra.firstElementChild.style.width = `${(100 * total) / ventana.largo}%`;
  const sitio = (ventana.origen / total) * barra.scrollWidth;
  if (Math.abs(barra.scrollLeft - sitio) > 1) barra.scrollLeft = sitio;
}

/* Lo que hay en `ancla` no se mueve de sitio. */
function acercar(aumento, ancla = posicion()) {
  const parte = limitar((ancla - ventana.origen) / ventana.largo, 0, 1);
  const largo = limitar(ventana.largo / aumento, Math.min(VENTANA_MINIMA_S, activo.total), activo.total);
  enmarcar(ancla - parte * largo, largo);
}

/* Si el instante se sale de lo que se ve, la línea lo sigue. */
function asomar() {
  const t = posicion();
  if (t < ventana.origen || t > ventana.origen + ventana.largo) enmarcar(t - 0.08 * ventana.largo, ventana.largo);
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
  const cifras = f?.cifrasDelCompilado ?? activo.archivo.cifras.filter(
    (c) => ["resolucion", "fps", "bitrate"].includes(c.clave)).map((c) => ({ ...c, marca: null }));
  pieIzquierdo.replaceChildren(`${nombre} · `, ...enLinea(cifras));
  pieDerecho.replaceChildren(...(f ? [`${duenoDe(f)} · `, ...enLinea(f.cifras)] : []));
  pieDerecho.title = f?.ruta ?? "";
  $("fuente").querySelector(".rotulos").replaceChildren(...(f ? [fuentesVivas.get(f.id).conversion.nodo,
    crear("div", { className: "controles" }, botonCalculo(f))] : []));
  juzgar(f, s);
  colorear($("fuente"), f);
  $("fuente").className = f ? "con-fuente" : CLASES[s.clase];
  for (const fila of $("capas").children) {
    fila.classList.toggle("a-la-vista", !!f && Number(fila.dataset.fuente) === f.id);
  }
}

/* Aquí la estrella no habla del grupo: dice con cuál de los dos se quedaría Tamiz en esta parte. */
async function juzgar(f, s) {
  const [delCompilado, deLaFuente] = $("cine").querySelectorAll(".veredicto");
  delCompilado.replaceChildren();
  deLaFuente.replaceChildren();
  if (!f) {
    if (s.clase === "hueco") {
      delCompilado.append(simbolo("mejor", "Se quedaría con el compilado: es lo único que hay de esta parte.", "span", "Se quedaría"));
    }
    return;
  }
  const clave = `${activo.id}-${f.id}`;
  if (!cotejos.has(clave)) {
    cotejos.set(clave, pedir(`/api/compilados/${activo.id}/cotejo/${f.id}`).catch((error) => {
      cotejos.delete(clave);
      return { gana: null, razon: error.message };
    }));
  }
  const { gana, razon } = await cotejos.get(clave);
  if (alLado !== f || !deLaFuente.isConnected || deLaFuente.children.length || delCompilado.children.length) return;
  if (gana) {
    (gana === "fuente" ? deLaFuente : delCompilado).append(
      simbolo("mejor", `${razon} Es solo una opinión sobre esta parte: no marca nada para descartar.`, "span", "Se quedaría"));
  } else deLaFuente.append(simbolo("duda", razon));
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
  if (tocando) asomar();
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
    asomar();
  },
});
$("acercar").onclick = () => acercar(AUMENTO);
$("alejar").onclick = () => acercar(1 / AUMENTO);
$("ajustar").onclick = () => enmarcar(0, activo.total);
$("desplazador").onscroll = (e) => {
  if (!activo) return;
  const origen = (e.target.scrollLeft / e.target.scrollWidth) * activo.total;
  if (Math.abs(origen - ventana.origen) > (1.5 * activo.total) / e.target.scrollWidth) enmarcar(origen, ventana.largo);
};
/* Ctrl y la rueda acercan donde está el ratón; Mayús, o un panel táctil de lado, desplazan. */
$("linea-compilado").addEventListener("wheel", (e) => {
  const caja = $("regla-compilado").getBoundingClientRect();
  if (e.clientX < caja.left) return;
  const deLado = e.deltaX || (e.shiftKey ? e.deltaY : 0);
  if (e.ctrlKey || e.metaKey) {
    const ancla = ventana.origen + ((e.clientX - caja.left) / caja.width) * ventana.largo;
    acercar(e.deltaY < 0 ? 1.25 : 0.8, ancla);
  } else if (deLado) enmarcar(ventana.origen + (deLado / caja.width) * ventana.largo, ventana.largo);
  else return;
  e.preventDefault();
}, { passive: false });
document.addEventListener("visibilitychange", () => { if (document.hidden) detener(); });
document.addEventListener("detener", detener);

function detener() {
  tocando = false;
  guia?.pause();
  for (const { video } of fuentesVivas.values()) video?.pause();
}
