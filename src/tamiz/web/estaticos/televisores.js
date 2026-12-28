/* La sección de televisores: los archivos del sitio abierto, sean videos o imágenes, por páginas de uno o de
   varios. Con uno solo es una vista previa; con más, sirven para compararlos a la vez.

   No saben qué hora es: siguen a una barra de reproducción. Cualquiera puede ponerles la suya con
   `conectar(barra)` y quitársela con `desconectar(barra)`. Una barra es un objeto con:

     reloj            el de `crearReloj`, que dice por dónde se va y si se reproduce
     situar(archivo)  dónde cae ese archivo en su línea:
       tramos           [{ desde, hasta, inicio, fin }]: ese trozo del archivo ocupa ese otro de la línea
       coincide         [[inicio, fin]] donde otro archivo enseña lo mismo, o null si no se comparan
       instante         en una imagen, el momento del que es; null si no se sabe, undefined si da igual

   Mientras no haya ninguna conectada usan la que traen: cada video empieza al principio y dura lo que dura. */

import { arrastrable } from "./arrastre.js";
import { botonCalculo } from "./calculo.js";
import { $, abrirMenu, alDobleClic, cifrasDeTarjeta, crear, crearImagen, nombreCorto, rotuloDeConversion } from "./comun.js";
import { botonFotograma } from "./fotograma.js";
import { crearLente } from "./lente.js";
import { crearLupa } from "./lupa.js";
import { estaOculto, reflejable } from "./ojo.js";
import { crearReloj } from "./reloj.js";
import { crearVideo, soltarVideo } from "./reproductor.js";
import { elegible } from "./seleccion.js";
import { insignias } from "./simbolos.js";
import { deslizador, enElArchivo, enLaLinea, limitar, minutos, ritmo } from "./tiempo.js";

const CLAVE = "tamiz.televisores";
const DE_ENTRADA = 2;
/* Un navegador no puede con muchos más videos a la vez. */
const MAXIMO = 36;
const SEPARACION = 8;
const ALTO_DEL_PIE = 24;
const DESVIO_LEVE = 0.03;
const DESVIO_GRAVE = 0.3;
// Lo que puede errar la alineación: apagar un televisor por menos sería un parpadeo.
const MARGEN = 0.25;
const PACIENCIA_MS = 4000;
/* Al recorrer los archivos deprisa no se pide cada video por el que se pasa. */
const REPOSO_MS = 150;
const CARGAS_A_LA_VEZ = 3;
const PRECARGA_MAXIMA = 40;
const RECORRIDO_DE_RUEDA = 50;

let sitio = null;
let monitores = [];
let preferidos = Number(localStorage.getItem(CLAVE)) || DE_ENTRADA;
let porPagina = 1;
let pagina = 0;
let rueda = 0;
let avisar = () => {};
/* Las imágenes ya abiertas, por su contenido: al pasar de una a otra no debe verse ningún hueco. */
let imagenes = new Map();

const lupa = crearLupa($("monitores"), ".pantalla");
crearLente($("monitores"), ".pantalla", ":scope > .medio");

const esVideo = ({ tipo }) => tipo === "video";
const claveDe = ({ miniatura }) => miniatura;
const encendibles = () => sitio.archivos.filter((a) => !estaOculto(a));

/* De qué momento es una imagen, dicho para que se lea. */
export const procedencia = (instante) => (instante === undefined ? ""
  : instante === null ? "no se sabe de qué instante es" : `fotograma en ${minutos(instante)}`);

/* `aviso(archivos)` recibe los que se ven cada vez que cambian. */
export function alEncender(aviso) {
  avisar = aviso;
}

/* Con `mantener` es el mismo sitio tras un cambio: siguen el instante, la página y los videos. */
export function abrirTelevisores(nuevo, mantener) {
  if (!mantener) cerrarTelevisores();
  sitio = nuevo;
  ajustarMando();
  prepararPaginas(mantener ? pagina : 0);
  precargar(imagenes);
}

export function cerrarTelevisores() {
  for (const m of monitores) apagar(m);
  monitores = [];
  sitio = null;
  imagenes = new Map();
  barra.reloj.soltar(seguidor);
  propia.reloj.parar();
  lupa.restablecer();
  $("monitores").replaceChildren($("sin-televisores"));
  avisar([]);
}

/* Lleva a la página en la que está, si no está oculto. */
export function mostrarEnTelevisores(archivo) {
  if (!sitio) return;
  const lugar = encendibles().indexOf(archivo);
  if (lugar >= 0 && Math.floor(lugar / porPagina) !== pagina) irAPagina(Math.floor(lugar / porPagina));
}

/* Ha cambiado el orden, o alguien ha usado un ojo: los televisores son para los que no están ocultos. */
export function repartirTelevisores() {
  if (sitio) prepararPaginas(pagina);
}

/* Solo ha cambiado lo que se dice de cada uno. */
export function refrescarTelevisores() {
  for (const m of monitores) ponerSimbolos(m);
}

/* La barra de reproducción que manda */

const propia = {
  reloj: crearReloj(() => pintarMando()),
  situar: ({ duracion }) => ({ tramos: [{ desde: 0, hasta: duracion, inicio: 0, fin: duracion }], coincide: null }),
};
let barra = propia;

export function conectar(nueva) {
  if (barra !== nueva) relevar(nueva);
  // Puede ser la misma con los archivos colocados de otra forma.
  else ponerAlDia();
}

export function desconectar(esta) {
  if (barra === esta) relevar(propia);
}

/* Lo que se estaba viendo sigue igual, contado ahora en la línea de la otra barra. */
function relevar(nueva) {
  const anterior = barra;
  const { tocando, posicion } = anterior.reloj;
  const guia = monitores.find((m) => esVideo(m.archivo))?.archivo;
  const t = guia && enElArchivo(anterior.situar(guia).tramos, posicion);
  anterior.reloj.soltar(seguidor);
  anterior.reloj.detener();
  barra = nueva;
  ajustarMando();
  ponerAlDia();
  if (!guia) return;
  barra.reloj.irA(enLaLinea(barra.situar(guia).tramos, t));
  if (tocando) barra.reloj.tocar();
}

function ponerAlDia() {
  if (barra === propia) propia.reloj.medir(Math.max(0, ...monitores.map((m) => (esVideo(m.archivo) ? m.archivo.duracion : 0))));
  $("mando").classList.toggle("sin-video", !propia.reloj.total);
  for (const m of monitores) {
    m.lugar = barra.situar(m.archivo);
    m.pedido = null;
    m.medio?.classList.toggle("espejo", m.archivo.pista.espejo);
    m.previa.classList.toggle("espejo", m.archivo.pista.espejo);
  }
  colocarTodos();
  if (monitores.length && barra.reloj.total) barra.reloj.seguir(seguidor);
  else barra.reloj.soltar(seguidor);
}

/* El mando deja su sitio en todas las páginas si en alguna hay videos: al pasar por una imagen, nada se mueve. */
function ajustarMando() {
  $("mando").hidden = barra !== propia || !sitio?.archivos.some(esVideo);
}

function pintarMando() {
  const { total, posicion } = propia.reloj;
  $("regla-mando").firstElementChild.style.width = `${total ? (100 * posicion) / total : 0}%`;
  $("regla-mando").ariaValueMax = total.toFixed(1);
  $("regla-mando").ariaValueNow = posicion.toFixed(1);
  $("regla-mando").ariaValueText = `${minutos(posicion)} de ${minutos(total)}`;
}

$("mando").prepend(...propia.reloj.botones);
deslizador($("regla-mando"), {
  total: () => propia.reloj.total, posicion: () => propia.reloj.posicion, irA: propia.reloj.irA,
});

/* Cuántos y cuáles */

function prepararPaginas(inicial) {
  const cantidad = encendibles().length;
  $("sin-televisores").hidden = cantidad > 0 || !sitio.archivos.length;
  porPagina = limitar(preferidos, 1, Math.min(MAXIMO, Math.max(1, cantidad)));
  $("cuantos").value = sitio.archivos.length ? porPagina : preferidos;
  irAPagina(inicial);
}

function irAPagina(numero) {
  const visibles = encendibles();
  const ultima = Math.max(0, Math.ceil(visibles.length / porPagina) - 1);
  pagina = limitar(numero, 0, ultima);
  $("pagina").textContent = `${pagina + 1} / ${ultima + 1}`;
  $("previa").disabled = pagina === 0;
  $("siguiente").disabled = pagina === ultima;
  $("paso-de-pagina").hidden = ultima === 0;
  encender(visibles.slice(pagina * porPagina, (pagina + 1) * porPagina));
}

function elegirCuantos(n) {
  // Se sigue viendo el primero que ya estaba en pantalla.
  const primero = pagina * porPagina;
  preferidos = limitar(Math.round(n), 1, MAXIMO);
  localStorage.setItem(CLAVE, preferidos);
  prepararPaginas(0);
  if (primero) irAPagina(Math.floor(primero / porPagina));
}

/* La lista ofrece uno, los pares y todos; escribiéndolo vale cualquier número. */
$("cuantos").onchange = () => {
  const n = Number($("cuantos").value);
  if (n >= 1) elegirCuantos(n);
  else $("cuantos").value = porPagina;
};
$("cuantos").onfocus = () => $("cuantos").select();
$("cuantos").onkeydown = (e) => { if (e.key === "Enter") $("cuantos").blur(); };
$("ver-cuantos").onclick = () => {
  const tope = Math.min(MAXIMO, sitio.archivos.length ? encendibles().length : DE_ENTRADA);
  const numeros = [1];
  for (let n = 2; n <= tope; n += 2) numeros.push(n);
  const opciones = numeros.map((n) => ({
    texto: String(n), detalle: "", elegida: n === porPagina, alElegir: () => elegirCuantos(n),
  }));
  if (tope % 2 && tope > 1) {
    opciones.push({ texto: "Todos", detalle: String(tope), elegida: tope === porPagina, alElegir: () => elegirCuantos(tope) });
  }
  abrirMenu($("ver-cuantos"), opciones, { nota: "Para otro número, escríbelo." });
};
$("previa").onclick = () => irAPagina(pagina - 1);
$("siguiente").onclick = () => irAPagina(pagina + 1);

$("monitores").onwheel = (e) => {
  // Acercada, la rueda la recorre; de eso se encarga la lupa.
  if (e.defaultPrevented || !sitio) return;
  e.preventDefault();
  if (lupa.enUso(e)) return;
  // Un panel táctil manda muchos pasos pequeños; una rueda, pocos y grandes.
  rueda += e.deltaMode ? Math.sign(e.deltaY) * RECORRIDO_DE_RUEDA : e.deltaY;
  if (Math.abs(rueda) < RECORRIDO_DE_RUEDA) return;
  const paginas = Math.ceil(encendibles().length / porPagina);
  if (paginas > 1) irAPagina((pagina + Math.sign(rueda) + paginas) % paginas);
  rueda = 0;
};

function encender(archivos) {
  const antes = new Map(monitores.map((m) => [m.clave, m]));
  monitores = archivos.map((a) => sintonizar(antes.get(claveDe(a)) ?? crearMonitor(a), a));
  const nadaSigue = !monitores.some((m) => antes.has(m.clave));
  for (const m of antes.values()) {
    if (monitores.includes(m)) continue;
    apagar(m);
    m.figura.remove();
  }
  // Se cambia `order` y no el nodo, porque mover un video dentro de la página lo detiene.
  monitores.forEach((m, i) => {
    m.figura.style.order = i;
    if (!m.figura.isConnected) $("monitores").append(m.figura);
  });
  for (const vacio of $("monitores").querySelectorAll(".sin-senal")) vacio.remove();
  if (!sitio.archivos.length) $("monitores").append(...Array.from({ length: Math.min(preferidos, MAXIMO) }, sinSenal));
  if (nadaSigue && sitio.clase !== "grupo") {
    // En una caja no se compara: ni el instante ni el punto que se miraba significan nada en otro archivo.
    lupa.restablecer();
    propia.reloj.parar();
  }
  ponerAlDia();
  encajar();
  avisar(archivos);
}

const sinSenal = () => crear("figure", { className: "sin-senal" },
  crear("div", { className: "pantalla" }, crear("span", { className: "aviso", textContent: "Sin señal" })), crear("figcaption"));

/* En un grupo de solo imágenes todas se dibujan a la misma escala: al pasar de una a otra se ve cuánto
   cambian el tamaño, la proporción y el encuadre. En lo demás, cada archivo llena su televisor. */
function medidaComun() {
  if (sitio.clase !== "grupo" || sitio.archivos.some(esVideo)) return null;
  return { ancho: Math.max(...sitio.archivos.map((a) => a.ancho)), alto: Math.max(...sitio.archivos.map((a) => a.alto)) };
}

/* Las columnas con las que se ven más grandes en el hueco que haya. */
function encajar() {
  const cuantos = $("monitores").querySelectorAll("figure").length;
  const estilo = getComputedStyle($("monitores"));
  const ancho = $("monitores").clientWidth - parseFloat(estilo.paddingLeft) - parseFloat(estilo.paddingRight);
  const alto = $("monitores").clientHeight;
  if (!cuantos || ancho <= 0) return;
  const comun = sitio.archivos.length ? medidaComun() : null;
  const razones = monitores.map(({ archivo }) => (comun ?? archivo).ancho / (comun ?? archivo).alto || 1);
  const razon = razones.sort((a, b) => a - b)[Math.floor(razones.length / 2)] ?? 16 / 9;
  let mejor = { lado: -Infinity };
  for (let columnas = 1; columnas <= cuantos; columnas += 1) {
    const filas = Math.ceil(cuantos / columnas);
    const celda = (ancho + SEPARACION) / columnas - SEPARACION;
    const pantalla = (alto + SEPARACION) / filas - SEPARACION - ALTO_DEL_PIE;
    const lado = Math.min(celda, pantalla * razon);
    if (lado > mejor.lado) mejor = { lado, columnas, filas };
  }
  $("monitores").style.setProperty("--columnas", mejor.columnas);
  $("monitores").style.setProperty("--filas", mejor.filas);
}
new ResizeObserver(encajar).observe($("monitores"));

/* Cada televisor */

function crearMonitor(archivo) {
  const { acciones } = sitio;
  const video = esVideo(archivo);
  const abrir = video ? "abrirlo en tu reproductor" : "abrirla en tu visor de imágenes";
  const conversion = rotuloDeConversion();
  // Debajo de lo demás: mientras se abre el original, nunca se ve un hueco.
  const previa = crear("img", { className: "previa", src: archivo.miniatura, alt: "", draggable: false });
  const simbolos = crear("div");
  const aviso = crear("span", { className: "aviso" });
  const situacion = crear("small");
  const rotulo = crear("span");
  const m = {
    archivo, clave: claveDe(archivo), previa, medio: null, conversion, simbolos, aviso, situacion, rotulo,
    lugar: barra.situar(archivo), fallo: false, pedido: null, debido: 0, espera: 0, rezagado: false, turno: 0,
  };
  const camara = video ? [botonFotograma(archivo, () => enElArchivo(m.lugar.tramos, barra.reloj.posicion))] : [];
  m.figura = crear("figure", {},
    crear("div", { className: "pantalla", title: `Doble clic para ${abrir}` }, previa, aviso, simbolos, conversion.nodo,
      crear("div", { className: "controles" }, ...camara, botonCalculo(archivo))),
    crear("figcaption", {}, rotulo, situacion));
  elegible(reflejable(m.figura, archivo), archivo);
  alDobleClic(m.figura, () => acciones.abrirFuera(archivo));
  arrastrable(m.figura, archivo, acciones.trasladar, { ...acciones.cambiarDeSitio, orden: () => sitio.archivos });
  m.figura.onclick = (e) => { if (!e.target.closest("button")) acciones.ver(archivo); };
  if (video) m.turno = setTimeout(() => enchufar(m), REPOSO_MS);
  else proyectar(m);
  return m;
}

function enchufar(m) {
  m.medio = crearVideo(m.archivo.id, () => { m.fallo = true; }, m.conversion.mostrar);
  m.medio.classList.add("medio");
  m.medio.classList.toggle("espejo", m.archivo.pista.espejo);
  m.medio.addEventListener("loadeddata", () => m.previa.remove(), { once: true });
  m.previa.after(m.medio);
}

function proyectar(m) {
  m.medio = imagenDe(m.archivo);
  m.previa.after(m.medio);
  m.medio.addEventListener("error", () => { if (monitores.includes(m)) colocar(m); });
}

function imagenDe(archivo) {
  const clave = claveDe(archivo);
  if (!imagenes.has(clave)) {
    const imagen = crearImagen(archivo);
    imagen.className = "medio";
    imagen.decoding = "sync";
    imagenes.set(clave, imagen);
  }
  return imagenes.get(clave);
}

async function precargar(estas) {
  const cola = sitio.archivos.filter((a) => !esVideo(a)).slice(0, PRECARGA_MAXIMA);
  const obrero = async () => {
    // Si se abre otro grupo, se deja de pedir.
    while (cola.length && imagenes === estas) await imagenDe(cola.shift()).decode().catch(() => {});
  };
  await Promise.all(Array.from({ length: CARGAS_A_LA_VEZ }, obrero));
}

function apagar(m) {
  clearTimeout(m.turno);
  if (esVideo(m.archivo) && m.medio) soltarVideo(m.medio);
}

/* Al actualizar el sitio, el mismo archivo puede cambiar de número o de símbolos. */
function sintonizar(m, archivo) {
  m.archivo = archivo;
  m.rotulo.textContent = `${archivo.numero} · ${nombreCorto(archivo.ruta)}`;
  m.rotulo.parentElement.title = `${archivo.ruta}\n${cifrasDeTarjeta(archivo)}`;
  const { ancho, alto } = medidaComun() ?? archivo;
  for (const [nombre, valor] of Object.entries({
    "--ancho": ancho, "--alto": alto, "--propio-ancho": archivo.ancho, "--propio-alto": archivo.alto,
  })) m.figura.style.setProperty(nombre, valor || 1);
  ponerSimbolos(m);
  return m;
}

function ponerSimbolos(m) {
  const nuevos = insignias(m.archivo, sitio.acciones.irAUso);
  m.simbolos.replaceWith(nuevos);
  m.simbolos = nuevos;
}

function anunciar(m, texto, clase) {
  if (m.situacion.textContent !== texto) m.situacion.textContent = texto;
  if (m.figura.className !== clase) m.figura.className = clase;
  const aviso = clase === "apagado" ? texto : "";
  if (m.aviso.textContent !== aviso) m.aviso.textContent = aviso;
}

/* Deja el televisor donde toca. Devuelve su tramo activo o null si ahora está apagado. Una imagen se ve
   siempre: solo se dice de qué instante es y si es el que se está viendo. */
function colocar(m) {
  const { tramos, coincide, instante } = m.lugar;
  const { posicion, total } = barra.reloj;
  if (!esVideo(m.archivo)) {
    const aqui = typeof instante === "number" && Math.abs(posicion - instante) <= MARGEN;
    anunciar(m, m.medio.dataset.fallo ? "tu navegador no abre este formato: se ve su miniatura" : procedencia(instante),
      aqui ? "coordinado" : "");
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
    const junto = coincide?.some(([a, b]) => ahora >= a - MARGEN && ahora < b + MARGEN);
    anunciar(m, !coincide ? "" : junto ? "coordinado" : "solo en esta pista", junto ? "coordinado" : "");
    m.debido = enElArchivo([activo], ahora);
  } else {
    const siguiente = tramos.find((x) => x.inicio > ahora);
    anunciar(m, !siguiente ? `terminó en ${minutos(tramos.at(-1).fin)}`
      : `${siguiente === tramos[0] ? "empieza" : "sigue"} en ${minutos(siguiente.inicio)}`, "apagado");
    // Se deja preparado en su próxima entrada para que arranque a tiempo.
    m.debido = siguiente ? siguiente.desde : tramos.at(-1).hasta;
  }
  if (m.medio?.duration) m.debido = Math.min(m.debido, Math.max(0, m.medio.duration - 0.05));
  return activo ?? null;
}

/* Los que hay que mover, con su tramo. */
const colocarTodos = () => monitores.map((m) => [m, colocar(m)]).filter(([m]) => esVideo(m.archivo));

function llevar(m, margen) {
  const { medio, debido } = m;
  if (!medio || medio.seeking || medio.readyState < 1 || m.pedido === debido) return;
  if (Math.abs(medio.currentTime - debido) <= margen) return;
  m.pedido = debido;
  medio.currentTime = debido;
}

/* Un video sin datos detiene el reloj para todos, pero no indefinidamente. */
function preparado(m, ahora) {
  if (m.medio?.readyState >= 3 && !m.medio.seeking) {
    m.espera = 0;
    m.rezagado = false;
    return true;
  }
  m.espera ||= ahora;
  if (ahora - m.espera > PACIENCIA_MS) m.rezagado = true;
  return m.rezagado;
}

function reproducir(m, activo) {
  const { medio } = m;
  if (!medio) return;
  const error = m.debido - medio.currentTime;
  if (Math.abs(error) > DESVIO_GRAVE) llevar(m, DESVIO_GRAVE);
  const correccion = Math.abs(error) > DESVIO_LEVE ? limitar(error, -0.15, 0.15) : 0;
  const velocidad = limitar(ritmo(activo) * (1 + correccion), 0.25, 4);
  if (Math.abs(medio.playbackRate - velocidad) > 0.005) medio.playbackRate = velocidad;
  if (medio.paused && !medio.ended) medio.play().catch(() => {});
}

/* Lo que el reloj necesita de los televisores. */
const seguidor = {
  // Se mira a todos aunque uno no esté listo: cada uno cuenta su espera.
  listo: (ahora) => colocarTodos().filter(([m, activo]) => activo && !preparado(m, ahora)).length === 0,
  acompanar(avanza) {
    for (const [m, activo] of colocarTodos()) {
      if (avanza && activo) reproducir(m, activo);
      else {
        if (m.medio && !m.medio.paused) m.medio.pause();
        llevar(m, barra.reloj.tocando && activo ? DESVIO_GRAVE : 0.02);
      }
    }
  },
  saltar() { for (const m of monitores) m.pedido = null; },
  detener() { for (const m of monitores) if (esVideo(m.archivo)) m.medio?.pause(); },
};
