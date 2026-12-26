/* Pistas: todos los videos del grupo sobre una línea de tiempo común.

   Manda un reloj propio y cada video lo sigue. Ninguno hace de guía, porque cualquiera
   puede empezar tarde, acabar antes o tener un corte. */

import { arrastrable } from "./arrastre.js";
import { botonCalculo } from "./calculo.js";
import { $, alDobleClic, crear, describir, equis, estrella, explicable, ocultarGlobo, ordenar,
  reflejable } from "./comun.js";

const TELEVISORES_DE_ENTRADA = 12;
const SEPARACION = 8;
const ALTO_DEL_PIE = 24;
const DESVIO_LEVE = 0.03;
const DESVIO_GRAVE = 0.3;
// Lo que puede errar la alineación: apagar un televisor por menos sería un parpadeo.
const MARGEN = 0.25;
const PACIENCIA_MS = 4000;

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

const limitar = (x, minimo, maximo) => Math.min(maximo, Math.max(minimo, x));
const ritmo = (x) => (x.hasta - x.desde) / (x.fin - x.inicio);

function minutos(s, decimales = 1) {
  const redondo = Number(s.toFixed(decimales));
  const resto = (redondo % 60).toFixed(decimales).padStart(decimales ? 3 + decimales : 2, "0");
  return `${Math.floor(redondo / 60)}:${resto}`;
}

/* Con `mantener` es el mismo grupo tras un cambio: siguen el instante, la página y los videos. */
export function abrirPistas(numero, nuevas, archivos, nuevasAcciones, mantener) {
  if (!mantener) cerrarPistas();
  ocultarGlobo();
  grupo = numero;
  acciones = nuevasAcciones;
  const porId = new Map(archivos.map((a) => [a.id, a]));
  pistas = nuevas.map((p, i) => ({ ...p, numero: i + 1, archivo: porId.get(p.id) }));
  enTeles = ordenar([...pistas], colocados.get(grupo));
  total = Math.max(...pistas.map((p) => p.tramos.at(-1).fin));
  posicion = mantener ? Math.min(posicion, total) : 0;
  $("carriles").replaceChildren(...pistas.map(carril));
  $("pistas").hidden = false;
  if (!mantener) $("recorrido").scrollTop = 0;
  pintarRegla();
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
  $("monitores").replaceChildren();
  $("carriles").replaceChildren();
  $("pistas").hidden = true;
}

function situar(nodo, inicio, fin, origen = 0, largo = total) {
  nodo.style.left = `${(100 * (inicio - origen)) / largo}%`;
  nodo.style.width = `${(100 * (fin - inicio)) / largo}%`;
  return nodo;
}

function carril(p) {
  const { ruta } = p.archivo;
  const corte = ruta.lastIndexOf("/") + 1;
  const rasgos = [];
  const velocidad = ritmo(p.tramos[0]);
  if (Math.abs(velocidad - 1) > 0.02) rasgos.push(`va a ×${(1 / velocidad).toFixed(2)}`);
  if (p.espejo) rasgos.push("espejo");
  if (!p.alineada) rasgos.push("sin alinear");
  if (corte) rasgos.push(ruta.slice(0, corte - 1));
  const cifras = p.cifras.flatMap((c, i) => {
    const nodo = crear(c.marca ? "b" : "span", {
      className: c.marca ?? "", title: c.nota, textContent: c.texto,
    });
    return [...(i ? [" · "] : []), c.marca === "especial" ? explicable(nodo, c.nota) : nodo];
  });
  const cabeza = crear("div", { className: "cabeza" },
    crear("span", { className: "nombre" }, `${p.numero} · ${ruta.slice(corte)} `,
      crear("small", { textContent: rasgos.join(" · ") })),
    crear("div", { className: "controles" },
      ...estrella(p.archivo), botonCalculo(p.archivo), equis(p.archivo, acciones.decidir)),
    crear("small", { className: "cifras" }, ...cifras));
  cabeza.onpointerenter = () => {
    cabeza.title = [ruta, rasgos.join(" · "), describir(p.archivo), p.archivo.motivo].join("\n");
  };
  arrastrable(cabeza, p.archivo, acciones.trasladar, haciaOtroTelevisor(p.id));
  const clips = p.tramos.map((x) => situar(crear("div", { className: "clip" },
    ...p.coincide.filter(([a, b]) => b > x.inicio && a < x.fin).map(([a, b]) => situar(
      crear("div", { className: "coincide" }),
      Math.max(a, x.inicio), Math.min(b, x.fin), x.inicio, x.fin - x.inicio))), x.inicio, x.fin));
  return reflejable(
    crear("div", { className: "carril" }, cabeza, crear("div", { className: "via" }, ...clips)), p.archivo,
  );
}

function pintarRegla() {
  const pasos = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600];
  const paso = pasos.find((x) => total / x <= 10) ?? total / 10;
  const marcas = [];
  for (let t = 0; t < total * 0.97; t += paso) {
    const marca = crear("span", { textContent: minutos(t, paso < 1 ? 1 : 0) });
    marca.style.left = `${(100 * t) / total}%`;
    marcas.push(marca);
  }
  $("marcas").replaceChildren(...marcas);
}

function pintarCursor() {
  $("cursor").style.left = `${(100 * posicion) / total}%`;
  $("reloj").textContent = `${minutos(posicion)} / ${minutos(total)}`;
  $("zona").ariaValueNow = posicion.toFixed(1);
  $("zona").ariaValueText = minutos(posicion);
  $("tocar").textContent = tocando ? "Pausar" : "Reproducir";
}

/* Televisores: siempre a la vista, por páginas de 1, 2, 4, 6… hasta todos los del grupo. */

function prepararPaginas(inicial) {
  const cantidad = pistas.length;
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
  const ultima = Math.ceil(pistas.length / porPagina) - 1;
  pagina = limitar(numero, 0, ultima);
  $("pagina").textContent = `${pagina + 1} / ${ultima + 1}`;
  $("previa").disabled = pagina === 0;
  $("siguiente").disabled = pagina === ultima;
  encenderPagina();
}

function encenderPagina() {
  encender(enTeles.slice(pagina * porPagina, (pagina + 1) * porPagina));
}

/* Al soltar una pista o un televisor sobre otro, los dos videos se cambian el sitio, aunque uno
   de ellos esté en otra página. */
function haciaOtroTelevisor(id) {
  const deQuien = (figura) => Number(figura.dataset.refleja);
  return {
    vecino: (nodo) => {
      const figura = nodo?.closest("#monitores figure") ?? null;
      return figura && deQuien(figura) !== id ? figura : null;
    },
    intercambiar: (figura) => {
      const [i, j] = [id, deQuien(figura)].map((x) => enTeles.findIndex((p) => p.id === x));
      [enTeles[i], enTeles[j]] = [enTeles[j], enTeles[i]];
      colocados.set(grupo, enTeles.map((p) => p.id));
      encenderPagina();
    },
  };
}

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

/* El navegador abre seis conexiones por nombre de servidor, y un video que ya tiene bastante
   retiene la suya varios segundos. Por eso los videos van por el otro nombre de este mismo
   equipo: así nunca hacen esperar a las decisiones ni a las miniaturas. */
const OTRO_NOMBRE = `http://${location.hostname === "localhost" ? "127.0.0.1" : "localhost"}:${location.port}`;

function crearMonitor(pista) {
  const video = crear("video", { muted: true, preload: "auto", playsInline: true });
  const aviso = crear("span", { className: "aviso" });
  const numero = crear("span");
  const situacion = crear("small");
  const figura = crear("figure", {},
    crear("div", { className: "pantalla", title: "Doble clic para abrirlo en tu reproductor" }, video, aviso,
      ...estrella(pista.archivo),
      crear("div", { className: "controles" },
        botonCalculo(pista.archivo), equis(pista.archivo, acciones.decidir))),
    crear("figcaption", { title: pista.archivo.ruta }, numero, " · ", situacion));
  reflejable(figura, pista.archivo);
  alDobleClic(figura, () => acciones.abrirFuera(pista.archivo));
  arrastrable(figura, pista.archivo, acciones.trasladar, haciaOtroTelevisor(pista.id));
  const m = {
    pista, video, aviso, numero, situacion, figura,
    fallo: false, pedido: null, espera: 0, rezagado: false,
  };
  const ruta = `/medio/${pista.id}`;
  video.onerror = () => {
    video.onerror = () => { m.fallo = true; };
    video.src = ruta;
  };
  video.src = OTRO_NOMBRE + ruta;
  return m;
}

/* Al actualizar el grupo, el mismo video puede cambiar de número, de sitio o de orientación. */
function sintonizar(m, pista) {
  m.pista = pista;
  m.pedido = null;
  m.numero.textContent = pista.numero;
  m.video.classList.toggle("espejo", pista.espejo);
  return m;
}

function soltar(m) {
  // Sin esto el navegador sigue descargando y retiene la conexión.
  m.video.onerror = null;
  m.video.pause();
  m.video.removeAttribute("src");
  m.video.load();
}

function anunciar(m, texto, clase) {
  if (m.situacion.textContent !== texto) m.situacion.textContent = texto;
  m.figura.className = clase;
  m.aviso.textContent = clase === "apagado" ? texto : "";
}

/* Deja el monitor donde toca. Devuelve su tramo activo o null si ahora está apagado. */
function colocar(m) {
  const { tramos, coincide } = m.pista;
  if (m.fallo) {
    anunciar(m, "el navegador no puede reproducirlo", "apagado");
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

function latir(ahora) {
  latiendo = monitores.length > 0;
  if (!latiendo) return;
  const paso = Math.min((ahora - anterior) / 1000, 0.25);
  anterior = ahora;
  let activos = monitores.map((m) => [m, colocar(m)]);
  const listos = activos.filter(([m, x]) => x && !preparado(m, ahora)).length === 0;
  if (tocando && listos) {
    posicion = Math.min(total, posicion + paso);
    if (posicion >= total) tocando = false;
    activos = monitores.map((m) => [m, colocar(m)]);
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
  for (const m of monitores) m.pedido = null;
  pintarCursor();
}

function alternar() {
  if (!monitores.length) return;
  if (!tocando && posicion >= total - 0.05) irA(0);
  tocando = !tocando;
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

const zona = $("zona");
const segunRaton = (e) => {
  const caja = zona.getBoundingClientRect();
  irA(((e.clientX - caja.left) / caja.width) * total);
};
zona.onpointerdown = (e) => { zona.setPointerCapture(e.pointerId); segunRaton(e); };
zona.onpointermove = (e) => { if (zona.hasPointerCapture(e.pointerId)) segunRaton(e); };
zona.onkeydown = (e) => {
  const destino = {
    ArrowLeft: posicion - 1, ArrowRight: posicion + 1, Home: 0, End: total,
  }[e.key];
  if (destino === undefined) return;
  e.preventDefault();
  irA(destino);
};
// En una pestaña oculta el reloj se detiene, pero los videos no.
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) return;
  tocando = false;
  for (const m of monitores) m.video.pause();
  if (monitores.length) pintarCursor();
});
