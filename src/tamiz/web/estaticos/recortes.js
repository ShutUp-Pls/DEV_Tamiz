/* Recortar un compilado: la última pista de su línea de tiempo.

   Muestra todas las secciones, cubiertas o no, y encima los intervalos elegidos. Pulsar una sección la
   elige, arrastrar en un hueco traza un intervalo libre y sus asas lo ajustan; cerca de un borde se
   pegan solas. Dentro de la pista, el intervalo se mueve; si se saca de ella, viaja como cualquier
   archivo y al soltarlo en un grupo se crea el clip. Los campos de abajo lo ajustan al milisegundo.

   Con lo elegido se crean clips o, al contrario, una copia del compilado sin esas partes. Y para quedarse
   solo con lo que hace falta, lo cubierto o lo que no lo está se elige de una vez y se pregunta qué hacer. */

import { iniciarViaje, seguirPuntero } from "./arrastre.js";
import { campoDeTiempo } from "./campo.js";
import { $, avisar, crear, dibujo } from "./comun.js";
import { destinosDeVideo } from "./panel.js";
import { preguntarPorLasPartes } from "./preguntas.js";
import { limitar, minutos } from "./tiempo.js";

const MINIMO_S = 0.3;
const IMAN_PX = 9;
const FUERA_PX = 22;
const PASO_S = 0.1;

let c = null;
let h = {};
/* { inicio, fin, nodo }. El actual es el que se ajusta con los campos; se crean clips de todos. */
let intervalos = [];
let actual = null;
let creando = false;
let via = null;
let linea = null;
let cabecera = null;

/* `herramientas` son las de la línea de tiempo: { ubicar, colorear, ventana, posicion, irA, reproducir,
   describir(seccion), crearClips(archivo, intervalos, destino), montar(archivo, intervalos, { quitar,
   sustituir, destino }) }. Si es el mismo compilado tras un cambio, siguen los intervalos. */
export function pistaDeRecorte(compilado, herramientas) {
  const previos = c?.id === compilado.id ? intervalos : [];
  c = compilado;
  h = herramientas;
  linea = crear("div", { className: "linea-iman", hidden: true });
  via = crear("div", { className: "via", title: "Pulsa una sección o arrastra para elegir un intervalo" },
    ...c.secciones.map((s) => h.ubicar(h.colorear(crear("div", {
      className: `trozo ${h.clase(s)}`, title: h.describir(s),
    }, h.letra(s)), s.fuente), s.inicio, s.fin)), linea);
  via.onpointerdown = pulsarVia;
  via.ondblclick = () => { if (actual) reproducir(); };
  cabecera = crear("small");
  const nodo = crear("div", { className: "carril recorte" },
    crear("div", { className: "cabeza" },
      crear("span", { className: "nombre", textContent: "Recortar" }), cabecera), via);
  intervalos = [];
  actual = null;
  // Si se ha recortado sobre sí mismo, puede durar menos.
  for (const { inicio, fin } of previos) if (fin <= c.total) anadir(inicio, fin);
  refrescar();
  ofrecerDestinos();
  return nodo;
}

export function cerrarRecortes() {
  c = null;
  intervalos = [];
  actual = null;
}

/* Los intervalos */

function anadir(inicio, fin) {
  const x = { inicio, fin };
  const asa = (lado, nombre) => {
    const nodo = crear("div", { className: `asa ${lado}`, role: "slider", tabIndex: 0, ariaLabel: nombre });
    nodo.onpointerdown = (e) => agarrar(e, x, lado);
    nodo.onkeydown = (e) => teclear(e, x, lado);
    nodo.onfocus = () => activar(x);
    return nodo;
  };
  x.asas = { inicio: asa("inicio", "Inicio del intervalo"), fin: asa("fin", "Fin del intervalo") };
  x.nodo = crear("div", { className: "intervalo", tabIndex: 0, role: "group" },
    x.asas.inicio, crear("span", {}), x.asas.fin);
  x.nodo.onpointerdown = (e) => mover(e, x);
  x.nodo.onkeydown = (e) => { if (e.target === x.nodo) teclear(e, x, null); };
  x.nodo.onfocus = () => activar(x);
  intervalos.push(x);
  actual = x;
  via.append(x.nodo);
  return x;
}

function quitar(x) {
  x.nodo.remove();
  intervalos = intervalos.filter((otro) => otro !== x);
  if (actual === x) actual = intervalos.at(-1) ?? null;
  refrescar();
}

function dejarSolo(x) {
  for (const otro of intervalos) if (otro !== x) otro.nodo.remove();
  intervalos = x ? [x] : [];
  actual = x;
}

function activar(x) {
  if (actual === x) return;
  actual = x;
  refrescar();
}

const enOrden = () => [...intervalos].sort((a, b) => a.inicio - b.inicio);
const comoTexto = (x) => `${minutos(x.inicio)} – ${minutos(x.fin)}`;

/* Pone la pista y los campos de acuerdo con los intervalos. */
function refrescar() {
  for (const x of intervalos) {
    h.ubicar(x.nodo, x.inicio, x.fin);
    x.nodo.classList.toggle("actual", x === actual);
    x.nodo.children[1].textContent = `${(x.fin - x.inicio).toFixed(1)} s`;
    x.nodo.title = `${comoTexto(x)}\nArrástralo a un grupo para crear el clip`;
    x.nodo.ariaLabel = `Intervalo de ${minutos(x.inicio)} a ${minutos(x.fin)}`;
    for (const [lado, asa] of Object.entries(x.asas)) {
      asa.dataset.tiempo = minutos(x[lado]);
      asa.ariaValueMin = "0";
      asa.ariaValueMax = c.total.toFixed(1);
      asa.ariaValueNow = x[lado].toFixed(1);
      asa.ariaValueText = minutos(x[lado]);
    }
  }
  const n = intervalos.length;
  cabecera.textContent = !n ? "pulsa una sección o arrastra" : n === 1 ? `${comoTexto(actual)}` : `${n} intervalos`;
  for (const [lado, campo] of Object.entries(campos)) {
    campo.poner(actual?.[lado] ?? (lado === "fin" ? c.total : 0), c.total, !actual);
  }
  $("recorte-duracion").textContent = actual ? `${(actual.fin - actual.inicio).toFixed(1)} s` : "";
  for (const [id, { clase }] of Object.entries(DE_UNA_VEZ)) {
    $(id).disabled = creando || !c.secciones.some((s) => s.clase === clase);
  }
  $("recorte-reproducir").disabled = $("recorte-quitar").disabled = !n;
  $("recorte-crear").disabled = $("recorte-eliminar").disabled = !n || creando;
  $("recorte-eliminar").textContent = n > 1 ? `Eliminar ${n} partes` : "Eliminar del video";
  $("recorte-crear").textContent = creando ? "Creando…" : n > 1 ? `Crear ${n} clips` : "Crear clip";
}

/* Cambia los bordes sin que se crucen ni se salgan. */
function ajustar(x, lado, t) {
  if (lado === "inicio") x.inicio = limitar(t, 0, x.fin - MINIMO_S);
  else x.fin = limitar(t, x.inicio + MINIMO_S, c.total);
  refrescar();
}

/* Se enseña lo que queda dentro: el final es el último fotograma, no el siguiente. */
const mirar = (x, lado) => h.irA(lado === "fin" ? x.fin - 0.05 : x.inicio);

/* Imán */

function bordes(menos) {
  const de = (z) => [z.inicio, z.fin];
  return [0, c.total, ...c.secciones.flatMap(de), ...c.fuentes.flatMap((f) => f.tramos.flatMap(de)),
    ...intervalos.filter((x) => x !== menos).flatMap(de)];
}

/* El borde más cercano a `t`, si está a unos píxeles. Con Alt no se pega. */
function imantar(t, e, menos, cursor = true) {
  linea.hidden = true;
  if ($("iman").ariaPressed !== "true" || e.altKey) return t;
  const margen = (IMAN_PX * h.ventana().largo) / via.clientWidth;
  const candidatos = cursor ? [...bordes(menos), h.posicion()] : bordes(menos);
  const cerca = candidatos.reduce((a, b) => (Math.abs(b - t) < Math.abs(a - t) ? b : a));
  if (Math.abs(cerca - t) > margen) return t;
  h.ubicar(linea, cerca, cerca);
  linea.hidden = false;
  return cerca;
}

function instanteBajo(e) {
  const caja = via.getBoundingClientRect();
  const { origen, largo } = h.ventana();
  return limitar(origen + ((e.clientX - caja.left) / caja.width) * largo, 0, c.total);
}

/* Con el ratón */

function pulsarVia(e) {
  if (e.button || e.target.closest(".intervalo")) return;
  e.preventDefault();
  const partida = instanteBajo(e);
  const sumar = e.ctrlKey || e.metaKey;
  let trazado = null;
  let origen = partida;
  seguirPuntero(e, {
    umbral: 4,
    mover(ahora) {
      if (!trazado) {
        origen = imantar(partida, ahora);
        if (!sumar) dejarSolo(null);
        trazado = anadir(origen, origen);
      }
      const t = imantar(instanteBajo(ahora), ahora, trazado, false);
      [trazado.inicio, trazado.fin] = [Math.min(origen, t), Math.max(origen, t)];
      refrescar();
      h.irA(t > origen ? t - 0.05 : t);
    },
    soltar(ahora, movido, cancelado) {
      linea.hidden = true;
      if (trazado && (cancelado || trazado.fin - trazado.inicio < MINIMO_S)) quitar(trazado);
      if (!movido && !cancelado) elegirSeccion(c.secciones.find((s) => partida < s.fin) ?? c.secciones.at(-1), e);
      actual?.nodo.focus({ preventScroll: true });
    },
  });
}

/* Clic, solo esa; Ctrl, además; Mayús, el intervalo se estira hasta ella. */
function elegirSeccion(s, e) {
  if (e.shiftKey && actual) {
    actual.inicio = Math.min(actual.inicio, s.inicio);
    actual.fin = Math.max(actual.fin, s.fin);
  } else {
    if (!(e.ctrlKey || e.metaKey)) dejarSolo(null);
    anadir(s.inicio, s.fin);
  }
  refrescar();
  mirar(actual, "inicio");
}

function agarrar(e, x, lado) {
  if (e.button) return;
  e.stopPropagation();
  activar(x);
  x.asas[lado].dataset.agarrada = "si";
  const desfase = instanteBajo(e) - x[lado];
  seguirPuntero(e, {
    umbral: 2,
    mover(ahora) {
      // El cursor de reproducción va detrás del asa: pegarse a él sería no moverse.
      ajustar(x, lado, imantar(instanteBajo(ahora) - desfase, ahora, x, false));
      mirar(x, lado);
    },
    soltar() {
      delete x.asas[lado].dataset.agarrada;
      linea.hidden = true;
    },
  });
}

/* Dentro de la pista cambia de sitio; fuera, viaja hacia un grupo y el intervalo vuelve al suyo. */
function mover(e, x) {
  if (e.button || e.target.closest(".asa")) return;
  e.stopPropagation();
  const sumar = e.ctrlKey || e.metaKey;
  const largo = x.fin - x.inicio;
  const previo = x.inicio;
  const desfase = instanteBajo(e) - x.inicio;
  let viaje = null;
  activar(x);
  seguirPuntero(e, {
    mover(ahora) {
      const caja = via.getBoundingClientRect();
      const dentro = ahora.clientY > caja.top - FUERA_PX && ahora.clientY < caja.bottom + FUERA_PX
        && ahora.clientX > caja.left - FUERA_PX;
      if (dentro && !creando) {
        viaje?.terminar(false);
        viaje = null;
        const libre = instanteBajo(ahora) - desfase;
        const porInicio = imantar(libre, ahora, x, false);
        const porFin = porInicio === libre ? imantar(libre + largo, ahora, x, false) - largo : porInicio;
        x.inicio = limitar(porFin, 0, c.total - largo);
        x.fin = x.inicio + largo;
        refrescar();
        h.irA(x.inicio);
        return;
      }
      linea.hidden = true;
      if (creando) return;
      if (!viaje) {
        [x.inicio, x.fin] = [previo, previo + largo];
        refrescar();
        viaje = iniciarViaje({
          imagen: c.archivo.miniatura, tipos: ["video"], alAbierto: true,
          texto: intervalos.length > 1 ? `${intervalos.length} clips` : `Clip de ${largo.toFixed(1)} s`,
        });
      }
      viaje.seguir(ahora);
    },
    soltar(_, movido, cancelado) {
      linea.hidden = true;
      const destino = viaje?.terminar(!cancelado);
      if (destino) crearClips(destino.dataset.destino);
      else if (!movido && sumar && intervalos.length > 1) quitar(x);
      else if (!movido && !sumar) {
        dejarSolo(x);
        refrescar();
      }
    },
  });
}

/* Con el teclado, sobre lo que tenga el foco: un asa o el intervalo entero */

function teclear(e, x, lado) {
  const paso = e.shiftKey ? 10 * PASO_S : PASO_S;
  const deAhora = lado ? x[lado] : x.inicio;
  const puntos = [...new Set(bordes(x))].sort((a, b) => a - b);
  const destino = {
    ArrowLeft: deAhora - paso, ArrowDown: deAhora - paso, ArrowRight: deAhora + paso, ArrowUp: deAhora + paso,
    PageUp: puntos.findLast((t) => t < deAhora - 0.05) ?? 0,
    PageDown: puntos.find((t) => t > deAhora + 0.05) ?? c.total, Home: 0, End: c.total,
  }[e.key];
  if (destino !== undefined) {
    if (lado) ajustar(x, lado, destino);
    else {
      const largo = x.fin - x.inicio;
      x.inicio = limitar(destino, 0, c.total - largo);
      x.fin = x.inicio + largo;
      refrescar();
    }
    mirar(x, lado ?? "inicio");
  } else if (e.key === "Delete" || e.key === "Backspace") {
    quitar(x);
    actual?.nodo.focus({ preventScroll: true });
  }
  else if (e.key === "Enter" || e.key === " ") reproducir();
  else return;
  e.preventDefault();
}

/* Los campos y botones de abajo */

/* Fijar un borde más allá del otro lo empuja: si no, no se podría empezar por cualquiera de los dos. */
function poner(lado, t) {
  if (!actual) anadir(...(lado === "inicio" ? [t, c.total] : [0, t]));
  const x = actual;
  x[lado] = limitar(t, lado === "inicio" ? 0 : MINIMO_S, lado === "inicio" ? c.total - MINIMO_S : c.total);
  if (x.fin - x.inicio < MINIMO_S) {
    if (lado === "inicio") x.fin = c.total;
    else x.inicio = 0;
  }
  refrescar();
}

const campos = Object.fromEntries([["inicio", "Inicio"], ["fin", "Fin"]].map(([lado, nombre]) => {
  $(`recorte-${lado}-aqui`).onclick = () => poner(lado, h.posicion());
  return [lado, campoDeTiempo($(`recorte-${lado}`), nombre, (t) => {
    if (actual) ajustar(actual, lado, t);
    else poner(lado, t);
    mirar(actual, lado);
  })];
}));

const ESQUINAS = "M1 1h4v1.6H2.6V5H1zM11 1h4v4h-1.6V2.6H11zM1 11h1.6v2.4H5V15H1zM13.4 11H15v4h-4v-1.6h2.4z";
for (const [id, trazo] of Object.entries({
  // Un corchete y la punta que lleva hasta él.
  "recorte-inicio-aqui": "M2 2h5v1.8H3.8v8.4H7V14H2zM7 8l6-4v8z",
  "recorte-fin-aqui": "M14 2H9v1.8h3.2v8.4H9V14h5zM9 8L3 4v8z",
  "recorte-reproducir": "M4 2.2v11.6L13.5 8z",
  iman: "M2 2h4.2v6a1.8 1.8 0 0 0 3.6 0V2H14v6A6 6 0 0 1 2 8zM3.3 3.3v1.6h1.6V3.3zM11.1 3.3v1.6h1.6V3.3z",
  "recorte-quitar": `${ESQUINAS}M5.3 4.2L8 6.9l2.7-2.7 1.1 1.1L9.1 8l2.7 2.7-1.1 1.1L8 9.1l-2.7 2.7-1.1-1.1L6.9 8 4.2 5.3z`,
  // Rayado, como se ven en la línea las que no están en ningún otro archivo; lleno, las cubiertas.
  "recorte-huecos": `${ESQUINAS}M4 6.6L6.6 4h1.9L4 8.5zM4 10.6L10.6 4H12v.5L4.5 12H4zM7.5 12L12 7.5v1.9L9.4 12z`,
  "recorte-cubiertas": `${ESQUINAS}M4 4h8v8H4z`,
})) $(id).append(dibujo(trazo));

$("iman").onclick = () => { $("iman").ariaPressed = String($("iman").ariaPressed !== "true"); };
const reproducir = () => h.reproducir(actual.inicio, actual.fin);
$("recorte-reproducir").onclick = reproducir;
$("recorte-quitar").onclick = () => {
  dejarSolo(null);
  refrescar();
};
$("recorte-crear").onclick = () => crearClips($("recorte-destino").value);
$("recorte-eliminar").onclick = () => montar({ quitar: true, sustituir: false });

/* Los dos botones que eligen todas las secciones de una clase. De entrada se propone lo que deja solo lo
   que ya está en otros archivos: quedarse con lo cubierto o quitar lo que no lo está. */
const DE_UNA_VEZ = {
  "recorte-huecos": { clase: "hueco", titulo: "Lo que no está en ningún otro archivo", quitar: true },
  "recorte-cubiertas": { clase: "cubierta", titulo: "Las partes cubiertas", quitar: false },
};
for (const [id, cuales] of Object.entries(DE_UNA_VEZ)) $(id).onclick = () => elegirDeUnaVez(cuales);

async function elegirDeUnaVez({ clase, titulo, quitar }) {
  const deQuien = c;
  const partes = [];
  for (const s of c.secciones.filter((x) => x.clase === clase)) {
    // Dos seguidas de fuentes distintas son una sola parte.
    if (partes.length && s.inicio - partes.at(-1).fin < 0.01) partes.at(-1).fin = s.fin;
    else partes.push({ inicio: s.inicio, fin: s.fin });
  }
  const elegibles = partes.filter((x) => x.fin - x.inicio >= MINIMO_S);
  if (!elegibles.length) {
    avisar(`Son partes de menos de ${MINIMO_S.toFixed(1).replace(".", ",")} s: no se pueden recortar.`);
    return;
  }
  dejarSolo(null);
  for (const { inicio, fin } of elegibles) anadir(inicio, fin);
  [actual] = intervalos;
  refrescar();
  const destino = $("recorte-destino");
  const respuesta = await preguntarPorLasPartes({
    titulo, quitar, cuantas: elegibles.length, total: c.total,
    elegido: elegibles.reduce((suma, x) => suma + x.fin - x.inicio, 0),
    destino: destino.value === "nuevo" ? "un grupo nuevo" : `«${destino.selectedOptions[0].textContent}»`,
  });
  if (respuesta && c === deQuien) montar(respuesta);
}

const montar = (como) => usarIntervalos((archivo, partes) => h.montar(
  archivo, partes, { ...como, destino: $("recorte-destino").value }));

const crearClips = (destino) => usarIntervalos((...datos) => h.crearClips(...datos, destino));

/* `hacer(archivo, intervalos)` crea archivos con ellos y dice si ha salido bien. */
async function usarIntervalos(hacer) {
  const deQuien = c;
  creando = true;
  refrescar();
  const hecho = await hacer(c.archivo, enOrden().map((x) => [x.inicio, x.fin]));
  creando = false;
  // Mientras tanto se puede haber pasado a otro.
  if (!c) return;
  if (hecho && c.id === deQuien.id) dejarSolo(null);
  refrescar();
}

/* Se conserva el elegido: lo normal es mandar varios clips al mismo grupo. */
export function ofrecerDestinos() {
  if (!c) return;
  const elegido = $("recorte-destino").value;
  $("recorte-destino").replaceChildren(
    ...destinosDeVideo().map(({ titulo, sitios }) => crear("optgroup", { label: titulo },
      ...sitios.map((g) => crear("option", { value: g.grupo, textContent: g.nombre })))),
    crear("option", { value: "nuevo", textContent: "＋ Nuevo grupo" }));
  $("recorte-destino").value = elegido || "-1";
  if (!$("recorte-destino").value) $("recorte-destino").value = "-1";
}
