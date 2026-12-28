/* Pistas: todos los videos del grupo sobre una línea de tiempo común, y sus imágenes en el instante del
   que son.

   Manda un reloj propio y cada video lo sigue. Ninguno hace de guía, porque cualquiera
   puede empezar tarde, acabar antes o tener un corte. */

import { arrastrable } from "./arrastre.js";
import { botonCalculo } from "./calculo.js";
import { $, alDobleClic, crear, crearImagen, describir, enLinea, ocultarGlobo, ordenar, recolocar,
  rotuloDeConversion } from "./comun.js";
import { botonFotograma } from "./fotograma.js";
import { botonParecidos } from "./parecidos.js";
import { crearLente } from "./lente.js";
import { crearLupa } from "./lupa.js";
import { botonOjo, estaOculto, reflejable } from "./ojo.js";
import { crearVideo, soltarVideo } from "./reproductor.js";
import { elegible } from "./seleccion.js";
import { insignias } from "./simbolos.js";
import { crearVentana, deslizador, limitar, minutos, ritmo, situar, ubicar } from "./tiempo.js";

const TELEVISORES_DE_ENTRADA = 12;
const SEPARACION = 8;
const ALTO_DEL_PIE = 24;
const DESVIO_LEVE = 0.03;
const DESVIO_GRAVE = 0.3;
// Lo que puede errar la alineación: apagar un televisor por menos sería un parpadeo.
const MARGEN = 0.25;
const PACIENCIA_MS = 4000;
// Las demás cifras están en la tarjeta de cálculo.
const SIN_SITUAR = "no se sabe de qué instante es";
const EN_LA_PISTA = ["duracion", "resolucion", "fps", "bitrate"];

let pistas = [];
// Las mismas pistas en el orden de los televisores, que se puede cambiar arrastrando.
let enTeles = [];
let grupo = null;
// Ese orden por grupo, en ids y hasta recargar la página.
const colocados = new Map();
let monitores = [];
let total = 0;
let posicion = 0;
let tocando = false;
let anterior = 0;
let latiendo = false;
let preferidos = TELEVISORES_DE_ENTRADA;
let porPagina = 1;
let pagina = 0;
let acciones = {};

const lupa = crearLupa($("monitores"), ".pantalla");
crearLente($("monitores"), ".pantalla", ":scope > :is(video, img)");
const ventana = crearVentana({
  lienzo: $("linea"), marcas: $("marcas"), barra: $("desplazador-pistas"), zona: $("recorrido"),
  total: () => total, posicion: () => posicion,
  alMover() {
    $("ajustar-pistas").hidden = ventana.entera();
    for (const marca of $("carriles").querySelectorAll(".instante")) orientar(marca);
  },
});

/* Con `mantener` es el mismo grupo tras un cambio: siguen el instante, la página y los videos. */
export function abrirPistas(numero, nuevas, archivos, nuevasAcciones, mantener) {
  if (!mantener) cerrarPistas();
  ocultarGlobo();
  grupo = numero;
  acciones = nuevasAcciones;
  const vista = mantener && !ventana.entera() ? { ...ventana } : null;
  const porId = new Map(archivos.map((a) => [a.id, a]));
  pistas = nuevas.map((p, i) => ({ ...p, numero: i + 1, archivo: porId.get(p.id) }));
  enTeles = ordenar([...pistas], colocados.get(grupo));
  total = Math.max(...pistas.map((p) => p.tramos.at(-1).fin)) || 1;
  posicion = mantener ? Math.min(posicion, total) : 0;
  $("carriles").replaceChildren(...pistas.map(carril));
  $("pistas").hidden = false;
  if (!mantener) $("recorrido").scrollTop = 0;
  ventana.enmarcar(vista?.origen ?? 0, vista?.largo ?? total);
  $("zona").ariaValueMax = total.toFixed(1);
  prepararPaginas(mantener ? pagina : 0);
  pintarCursor();
}

export function cerrarPistas() {
  ocultarGlobo();
  tocando = false;
  monitores.forEach(soltar);
  monitores = [];
  pistas = enTeles = [];
  lupa.restablecer();
  $("monitores").replaceChildren($("sin-televisores"));
  $("carriles").replaceChildren();
  $("pistas").hidden = true;
}

/* Para llegar a una desde fuera: a la vista su pista y también su televisor. */
export function mostrarPista(id) {
  if (!pistas.some((p) => p.id === id)) return;
  const lugar = encendibles().findIndex((p) => p.id === id);
  const suPagina = Math.floor(lugar / porPagina);
  if (lugar >= 0 && suPagina !== pagina) irAPagina(suPagina);
  $("carriles").querySelector(`[data-refleja="${id}"]`).scrollIntoView({ block: "nearest" });
}

/* Alguien ha usado un ojo: los televisores son para los que no están ocultos. */
export function repartirTelevisores() {
  if (pistas.length) prepararPaginas(pagina);
}

/* Solo ha cambiado lo que se dice de cada uno: ni los videos ni las pistas se tocan. */
export function refrescarPistas() {
  for (const p of pistas) {
    p.cifras = p.archivo.cifras;
    const nodo = $("carriles").querySelector(`[data-refleja="${p.id}"]`);
    nodo.querySelector(".cifras").textContent = cifrasDe(p);
    nodo.querySelector(".insignias").replaceWith(insignias(p.archivo, acciones.irAUso));
  }
  for (const m of monitores) ponerSimbolos(m);
}

const cifrasDe = (p) => enLinea(p.cifras.filter((c) => EN_LA_PISTA.includes(c.clave)));
const soltar = (m) => { if (m.video) soltarVideo(m.video); };
const esImagen = (p) => p.archivo.tipo === "imagen";
const instanteDe = (p) => `fotograma en ${minutos(p.tramos[0].inicio)}`;

function carril(p) {
  const { ruta } = p.archivo;
  const corte = ruta.lastIndexOf("/") + 1;
  const rasgos = [];
  const velocidad = esImagen(p) ? 1 : ritmo(p.tramos[0]);
  if (Math.abs(velocidad - 1) > 0.02) rasgos.push(`va a ×${(1 / velocidad).toFixed(2)}`);
  if (p.espejo) rasgos.push("espejo");
  if (esImagen(p)) rasgos.push(p.alineada ? instanteDe(p) : SIN_SITUAR);
  else if (!p.alineada && !p.archivo.enEspera) rasgos.push("sin alinear");
  if (corte) rasgos.push(ruta.slice(0, corte - 1));
  const cabeza = crear("div", { className: "cabeza" }, botonOjo(p.archivo, acciones.mirar),
    crear("span", { className: "nombre" }, `${p.numero} · ${ruta.slice(corte)} `,
      crear("small", { textContent: rasgos.join(" · ") })),
    crear("div", { className: "lado" },
      crear("div", { className: "controles" },
        ...(esImagen(p) ? [] : [botonFotograma(p.archivo, () => instanteEnSuVideo(p))]),
        botonParecidos(p.archivo), botonCalculo(p.archivo)),
      insignias(p.archivo, acciones.irAUso)),
    crear("small", { className: "cifras", textContent: cifrasDe(p) }));
  cabeza.onpointerenter = () => {
    cabeza.title = [ruta, rasgos.join(" · "), describir(p.archivo), p.archivo.motivo].filter(Boolean).join("\n");
  };
  arrastrable(cabeza, p.archivo, acciones.trasladar, {
    ...HACIA_OTRO_TELEVISOR, orden: () => pistas.map((x) => x.archivo),
  });
  const clips = esImagen(p) ? marcaDeInstante(p) : p.tramos.map((x) => ubicar(crear("div", { className: "clip" },
    ...p.coincide.filter(([a, b]) => b > x.inicio && a < x.fin).map(([a, b]) => situar(
      crear("div", { className: "coincide" }),
      Math.max(a, x.inicio), Math.min(b, x.fin), x.inicio, x.fin - x.inicio))), x.inicio, x.fin));
  const nodo = crear("div", { className: "carril" }, cabeza, crear("div", { className: "via" }, ...clips));
  return elegible(reflejable(nodo, p.archivo), p.archivo);
}

/* Dónde está la imagen en la línea. Al pulsarla se va a ese instante, para compararla con los videos. */
function marcaDeInstante(p) {
  if (!p.alineada) return [];
  const { inicio } = p.tramos[0];
  const marca = crear("button", {
    type: "button", className: "instante", title: `Ir a ${minutos(inicio)}`,
    ariaLabel: `Ir al instante de ${p.archivo.ruta}, ${minutos(inicio)}`, onclick: () => irA(inicio),
  }, crear("img", { src: p.archivo.miniatura, alt: "", draggable: false, loading: "lazy" }));
  marca.dataset.instante = inicio;
  return [ubicar(marca, inicio, inicio)];
}

/* Siempre hacia el lado donde hay más sitio, para que no se corte. */
function orientar(marca) {
  marca.classList.toggle("al-final", Number(marca.dataset.instante) > ventana.origen + ventana.largo / 2);
}

function pintarCursor() {
  ubicar($("cursor"), posicion, posicion);
  $("reloj").textContent = `${minutos(posicion)} / ${minutos(total)}`;
  $("zona").ariaValueNow = posicion.toFixed(1);
  $("zona").ariaValueText = minutos(posicion);
  $("tocar").textContent = tocando ? "Pausar" : "Reproducir";
}

/* Televisores: siempre a la vista, por páginas de 1, 2, 4, 6… hasta todos los del grupo. */

const encendibles = () => enTeles.filter((p) => !estaOculto(p.archivo));

function prepararPaginas(inicial) {
  const cantidad = encendibles().length;
  $("sin-televisores").hidden = cantidad > 0;
  const opciones = [1];
  for (let n = 2; n < cantidad; n += 2) opciones.push(n);
  if (cantidad > 1) opciones.push(cantidad);
  porPagina = opciones.findLast((n) => n <= preferidos);
  $("por-pagina").replaceChildren(...opciones.map((n) => crear("option", {
    value: n, textContent: n, selected: n === porPagina,
  })));
  $("paginas").hidden = cantidad < 2;
  irAPagina(inicial);
}

function irAPagina(numero) {
  const ultima = Math.max(0, Math.ceil(encendibles().length / porPagina) - 1);
  pagina = limitar(numero, 0, ultima);
  $("pagina").textContent = `${pagina + 1} / ${ultima + 1}`;
  $("previa").disabled = pagina === 0;
  $("siguiente").disabled = pagina === ultima;
  encenderPagina();
}

function encenderPagina() {
  encender(encendibles().slice(pagina * porPagina, (pagina + 1) * porPagina));
}

/* Al soltar una pista o un televisor sobre otro, los dos videos se cambian el sitio, aunque uno
   de ellos esté en otra página. Si son varios, van juntos a su lado. */
const deQuien = (figura) => Number(figura.dataset.refleja);
const HACIA_OTRO_TELEVISOR = {
  vecino: (nodo, ids) => {
    const figura = nodo?.closest("#monitores figure") ?? null;
    return figura && !ids.includes(deQuien(figura)) ? figura : null;
  },
  intercambiar: (figura, ids) => {
    enTeles = recolocar(enTeles, ids, deQuien(figura));
    colocados.set(grupo, enTeles.map((p) => p.id));
    encenderPagina();
  },
};

function encender(elegidas) {
  const antes = new Map(monitores.map((m) => [m.pista.id, m]));
  monitores = elegidas.map((p) => sintonizar(antes.get(p.id) ?? crearMonitor(p), p));
  for (const m of antes.values()) {
    if (monitores.includes(m)) continue;
    soltar(m);
    m.figura.remove();
  }
  // Se cambia `order` y no el nodo, porque mover un video dentro de la página lo detiene.
  monitores.forEach((m, i) => {
    m.figura.style.order = i;
    if (!m.figura.isConnected) $("monitores").append(m.figura);
  });
  encajar();
  if (!latiendo) {
    latiendo = true;
    anterior = performance.now();
    requestAnimationFrame(latir);
  }
}

/* Las columnas con las que los videos se ven más grandes en el hueco que haya. */
function encajar() {
  const { clientWidth: ancho, clientHeight: alto } = $("monitores");
  if (!monitores.length || !ancho) return;
  const razones = monitores.map(({ pista: { archivo: a } }) => a.ancho / a.alto || 1);
  const razon = razones.sort((a, b) => a - b)[Math.floor(razones.length / 2)];
  let mejor = { lado: -Infinity };
  for (let columnas = 1; columnas <= monitores.length; columnas += 1) {
    const filas = Math.ceil(monitores.length / columnas);
    const celda = (ancho + SEPARACION) / columnas - SEPARACION;
    const pantalla = (alto + SEPARACION) / filas - SEPARACION - ALTO_DEL_PIE;
    const lado = Math.min(celda, pantalla * razon);
    if (lado > mejor.lado) mejor = { lado, columnas, filas };
  }
  $("monitores").style.setProperty("--columnas", mejor.columnas);
  $("monitores").style.setProperty("--filas", mejor.filas);
}

function crearMonitor(pista) {
  const conversion = rotuloDeConversion();
  const simbolos = crear("div");
  const imagen = esImagen(pista) && crearImagen(pista.archivo);
  const video = imagen ? null : crearVideo(pista.id, () => { m.fallo = true; }, conversion.mostrar);
  const abrir = imagen ? "abrirla en tu visor de imágenes" : "abrirlo en tu reproductor";
  const aviso = crear("span", { className: "aviso" });
  const numero = crear("span");
  const situacion = crear("small");
  const figura = crear("figure", {},
    crear("div", { className: "pantalla", title: `Doble clic para ${abrir}` }, video ?? imagen, aviso,
      simbolos, conversion.nodo,
      crear("div", { className: "controles" }, botonCalculo(pista.archivo))),
    crear("figcaption", { title: pista.archivo.ruta }, numero, " · ", situacion));
  elegible(reflejable(figura, pista.archivo), pista.archivo);
  alDobleClic(figura, () => acciones.abrirFuera(pista.archivo));
  arrastrable(figura, pista.archivo, acciones.trasladar, {
    ...HACIA_OTRO_TELEVISOR, orden: () => enTeles.map((p) => p.archivo),
  });
  const m = {
    pista, video, medio: video ?? imagen, aviso, numero, situacion, figura, simbolos,
    fallo: false, pedido: null, espera: 0, rezagado: false,
  };
  return m;
}

/* Al actualizar el grupo, el mismo video puede cambiar de número, de sitio, de orientación o de símbolos. */
function sintonizar(m, pista) {
  m.pista = pista;
  m.pedido = null;
  m.numero.textContent = pista.numero;
  ponerSimbolos(m);
  m.medio.classList.toggle("espejo", pista.espejo);
  return m;
}

function ponerSimbolos(m) {
  const nuevos = insignias(m.pista.archivo, acciones.irAUso);
  m.simbolos.replaceWith(nuevos);
  m.simbolos = nuevos;
}

/* Lo que se ve de un video en este momento de la línea, en segundos suyos. Fuera de sus tramos, el
   borde más cercano. */
function instanteEnSuVideo({ tramos }) {
  const lejos = (x) => Math.max(x.inicio - posicion, posicion - x.fin, 0);
  const x = tramos.reduce((a, b) => (lejos(b) < lejos(a) ? b : a));
  return x.desde + (limitar(posicion, x.inicio, x.fin) - x.inicio) * ritmo(x);
}

function anunciar(m, texto, clase) {
  if (m.situacion.textContent !== texto) m.situacion.textContent = texto;
  m.figura.className = clase;
  m.aviso.textContent = clase === "apagado" ? texto : "";
}

/* Deja el monitor donde toca. Devuelve su tramo activo o null si ahora está apagado. Una imagen se ve
   siempre: solo se dice de qué instante es y si es el que se está viendo. */
function colocar(m) {
  const { tramos, coincide, alineada } = m.pista;
  if (!m.video) {
    const aqui = alineada && Math.abs(posicion - tramos[0].inicio) <= MARGEN;
    anunciar(m, alineada ? instanteDe(m.pista) : SIN_SITUAR, aqui ? "coordinado" : "");
    return null;
  }
  if (m.fallo) {
    anunciar(m, "no se ha podido leer este video", "apagado");
    return null;
  }
  const ahora = Math.min(posicion, total - 0.001);
  const activo = tramos.find((x) => ahora >= x.inicio && ahora < x.fin)
    ?? tramos.find((x) => ahora >= x.inicio - MARGEN && ahora < x.fin + MARGEN);
  if (activo) {
    const junto = coincide.some(([a, b]) => ahora >= a - MARGEN && ahora < b + MARGEN);
    anunciar(m, junto ? "coordinado" : "solo en esta pista", junto ? "coordinado" : "");
    const dentro = limitar(ahora, activo.inicio, activo.fin);
    m.debido = activo.desde + (dentro - activo.inicio) * ritmo(activo);
  } else {
    const siguiente = tramos.find((x) => x.inicio > ahora);
    anunciar(m, !siguiente ? `terminó en ${minutos(tramos.at(-1).fin)}`
      : `${siguiente === tramos[0] ? "empieza" : "sigue"} en ${minutos(siguiente.inicio)}`, "apagado");
    // Se deja preparado en su próxima entrada para que arranque a tiempo.
    m.debido = siguiente ? siguiente.desde : tramos.at(-1).hasta;
  }
  if (m.video.duration) m.debido = Math.min(m.debido, Math.max(0, m.video.duration - 0.05));
  return activo ?? null;
}

function buscar(m, margen) {
  const { video } = m;
  if (video.seeking || video.readyState < 1 || m.pedido === m.debido) return;
  if (Math.abs(video.currentTime - m.debido) <= margen) return;
  m.pedido = m.debido;
  video.currentTime = m.debido;
}

/* Un video sin datos detiene el reloj para todos, pero no indefinidamente. */
function preparado(m, ahora) {
  if (m.video.readyState >= 3 && !m.video.seeking) {
    m.espera = 0;
    m.rezagado = false;
    return true;
  }
  m.espera ||= ahora;
  if (ahora - m.espera > PACIENCIA_MS) m.rezagado = true;
  return m.rezagado;
}

function seguir(m, activo) {
  const { video } = m;
  const error = m.debido - video.currentTime;
  if (Math.abs(error) > DESVIO_GRAVE) buscar(m, DESVIO_GRAVE);
  const correccion = Math.abs(error) > DESVIO_LEVE ? limitar(error, -0.15, 0.15) : 0;
  const velocidad = limitar(ritmo(activo) * (1 + correccion), 0.25, 4);
  if (Math.abs(video.playbackRate - velocidad) > 0.005) video.playbackRate = velocidad;
  if (video.paused && !video.ended) video.play().catch(() => {});
}

/* Los que hay que mover, con su tramo. */
const colocarTodos = () => monitores.map((m) => [m, colocar(m)]).filter(([m]) => m.video);

function latir(ahora) {
  latiendo = monitores.length > 0;
  if (!latiendo) return;
  const paso = Math.min((ahora - anterior) / 1000, 0.25);
  anterior = ahora;
  let activos = colocarTodos();
  const listos = activos.filter(([m, x]) => x && !preparado(m, ahora)).length === 0;
  if (tocando && listos) {
    posicion = Math.min(total, posicion + paso);
    if (posicion >= total) tocando = false;
    ventana.asomar();
    activos = colocarTodos();
  }
  for (const [m, activo] of activos) {
    if (tocando && listos && activo) {
      seguir(m, activo);
    } else {
      if (!m.video.paused) m.video.pause();
      buscar(m, tocando && activo ? DESVIO_GRAVE : 0.02);
    }
  }
  pintarCursor();
  requestAnimationFrame(latir);
}

function irA(t) {
  posicion = limitar(t, 0, total);
  ventana.asomar();
  for (const m of monitores) m.pedido = null;
  pintarCursor();
}

function alternar() {
  if (!monitores.length) return;
  if (!tocando && posicion >= total - 0.05) irA(0);
  tocando = !tocando;
  // Sin esperar a que los videos estén listos para arrancar.
  if (tocando) ventana.asomar();
  for (const m of monitores) m.pedido = null;
  pintarCursor();
}

$("tocar").onclick = alternar;
$("previa").onclick = () => irAPagina(pagina - 1);
$("siguiente").onclick = () => irAPagina(pagina + 1);
$("por-pagina").onchange = (e) => {
  // Se sigue viendo el primero que ya estaba en pantalla.
  const primero = pagina * porPagina;
  porPagina = preferidos = Number(e.target.value);
  irAPagina(Math.floor(primero / porPagina));
};
new ResizeObserver(encajar).observe($("monitores"));

deslizador($("zona"), { total: () => total, posicion: () => posicion, irA, ventana: () => ventana });
$("ajustar-pistas").onclick = () => ventana.enmarcar(0, total);
// En una pestaña oculta el reloj se detiene, pero los videos no.
document.addEventListener("visibilitychange", () => { if (document.hidden) detener(); });
document.addEventListener("detener", detener);

function detener() {
  tocando = false;
  for (const m of monitores) m.video?.pause();
  if (monitores.length) pintarCursor();
}
