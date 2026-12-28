/* La vista de los grupos y las cajas: tres secciones que se colocan como las ventanas de un escritorio.

   Cada una está en la vista una vez o ninguna, y siempre queda al menos una. Se ponen, se quitan y se cambian
   de sitio con su cápsula, arriba en el centro, que está encendida cuando la sección se ve; también se
   arrastran por su título. Entre dos vecinas hay un borde que reparte el espacio.

   La disposición es un árbol: una hoja es el nombre de una sección, y una rama, dos partes en fila o en
   columna. Las secciones no se mueven dentro de la página, solo cambian de lugar en la pantalla: un video
   que se saca de donde está se detiene. */

import { callarClic, seguirPuntero } from "./arrastre.js";
import { $, avisar, crear, dibujar } from "./comun.js";
import { limitar } from "./tiempo.js";

const CLAVE = "tamiz.vista";
const NOMBRES = { tarjetas: "Tarjetas", televisores: "Televisores", pistas: "Pistas" };
const FILA = "fila";
const COLUMNA = "columna";
const DE_SERIE = {
  sentido: COLUMNA, reparto: 0.58,
  partes: [{ sentido: FILA, reparto: 0.38, partes: ["tarjetas", "televisores"] }, "pistas"],
};
/* Dónde se abre una sección apagada si solo se pulsa su cápsula. */
const LADO_PROPIO = { tarjetas: "izquierda", televisores: "arriba", pistas: "abajo" };
const LADOS = {
  izquierda: [FILA, true], derecha: [FILA, false], arriba: [COLUMNA, true], abajo: [COLUMNA, false],
};
const ENTERA = { x: 0, y: 0, ancho: 1, alto: 1 };
/* A esta distancia del borde de la vista, la sección ocupa ese lado entero. */
const BORDE_PX = 28;
/* La parte central de una sección, donde se intercambia con ella. */
const CENTRO = 0.18;
const PARTE_DE_LADO = 0.38;
const MINIMO_PX = 130;

const vista = $("vista");
const secciones = new Map([...vista.querySelectorAll("[data-seccion]")].map((n) => [n.dataset.seccion, n]));
const capsulas = new Map();
/* Cómo estaba todo justo antes de cerrar cada una, para que vuelva a su sitio. */
const antesDeCerrar = new Map();
let arbol = DE_SERIE;
let alCambiar = () => {};

const hojas = (n) => (typeof n === "string" ? [n] : n.partes.flatMap(hojas));
export const estaPuesta = (nombre) => hojas(arbol).includes(nombre);

function quitar(n, nombre) {
  if (typeof n === "string") return n === nombre ? null : n;
  const [a, b] = n.partes.map((x) => quitar(x, nombre));
  return a && b ? { ...n, partes: [a, b] } : a ?? b;
}

function juntar(n, nombre, lado, parte = 0.5) {
  const [sentido, delante] = LADOS[lado];
  return delante ? { sentido, reparto: parte, partes: [nombre, n] } : { sentido, reparto: 1 - parte, partes: [n, nombre] };
}

/* Qué hay y dónde, sin contar cuánto ocupa. */
const forma = (n) => JSON.stringify(n, (clave, valor) => (clave === "reparto" ? undefined : valor));

/* Cambia cada hoja por lo que diga `como`. */
const rehacer = (n, como) => (typeof n === "string" ? como(n) : { ...n, partes: n.partes.map((x) => rehacer(x, como)) });

/* Las dos partes de una rama, dentro del rectángulo que ocupa. Todo en proporción a la vista. */
function partir({ sentido, reparto }, { x, y, ancho, alto }) {
  return sentido === FILA
    ? [{ x, y, ancho: ancho * reparto, alto }, { x: x + ancho * reparto, y, ancho: ancho * (1 - reparto), alto }]
    : [{ x, y, ancho, alto: alto * reparto }, { x, y: y + alto * reparto, ancho, alto: alto * (1 - reparto) }];
}

/* Recorre el árbol: `enHoja(nombre, caja)` y `enRama(rama, caja, suSegundaParte)`. */
function trazar(n, caja, enHoja, enRama = () => {}) {
  if (typeof n === "string") {
    enHoja(n, caja);
    return;
  }
  const cajas = partir(n, caja);
  enRama(n, caja, cajas[1]);
  n.partes.forEach((x, i) => trazar(x, cajas[i], enHoja, enRama));
}

function encuadrar(nodo, { x, y, ancho, alto }) {
  for (const [lado, valor] of Object.entries({ left: x, top: y, width: ancho, height: alto })) {
    nodo.style[lado] = `${100 * valor}%`;
  }
}

/* Los bordes que reparten el espacio: uno por rama. Con doble clic, mitad y mitad. */
const bordes = [0, 1].map(() => {
  const nodo = crear("div", { className: "borde separador", title: "Arrastra para repartir el espacio; doble clic para dejar mitad y mitad" });
  const mover = (reparto) => {
    nodo.rama.reparto = reparto;
    colocar();
    guardar();
  };
  nodo.onpointerdown = (e) => {
    if (e.button) return;
    e.preventDefault();
    nodo.setPointerCapture(e.pointerId);
  };
  nodo.onpointermove = (e) => {
    if (!nodo.hasPointerCapture(e.pointerId)) return;
    const marco = vista.getBoundingClientRect();
    const { caja } = nodo;
    const enFila = nodo.rama.sentido === FILA;
    const largo = enFila ? caja.ancho * marco.width : caja.alto * marco.height;
    const lugar = enFila ? e.clientX - marco.left - caja.x * marco.width : e.clientY - marco.top - caja.y * marco.height;
    const minimo = Math.min(0.5, MINIMO_PX / largo);
    mover(limitar(lugar / largo, minimo, 1 - minimo));
  };
  nodo.ondblclick = () => mover(0.5);
  vista.append(nodo);
  return nodo;
});

function colocar() {
  const libres = [...bordes];
  trazar(arbol, ENTERA, (nombre, caja) => encuadrar(secciones.get(nombre), caja), (rama, caja, segunda) => {
    const borde = libres.shift();
    Object.assign(borde, { rama, caja, hidden: false });
    borde.dataset.sentido = rama.sentido;
    encuadrar(borde, segunda);
  });
  for (const borde of libres) borde.hidden = true;
}

const guardar = () => localStorage.setItem(CLAVE, JSON.stringify(arbol));

function disponer(nuevo) {
  arbol = nuevo;
  const puestas = hojas(arbol);
  for (const [nombre, nodo] of secciones) {
    const puesta = puestas.includes(nombre);
    nodo.hidden = !puesta;
    // La última no se puede cerrar.
    nodo.querySelector(".cerrar-seccion").hidden = puestas.length === 1;
    const capsula = capsulas.get(nombre);
    capsula.ariaPressed = String(puesta);
    capsula.title = `${NOMBRES[nombre]}: arrástrala a cualquier lado de la vista para ${puesta ? "cambiarla de sitio. Pulsa para cerrarla" : "colocarla. Pulsa para abrirla"}`;
  }
  colocar();
  guardar();
  alCambiar();
}

function cerrar(nombre) {
  const resto = quitar(arbol, nombre);
  if (!resto) {
    avisar("Tiene que quedar al menos una sección a la vista.");
    return;
  }
  antesDeCerrar.set(nombre, arbol);
  disponer(resto);
}

function abrir(nombre) {
  const previo = antesDeCerrar.get(nombre);
  // Solo si lo demás sigue en su sitio: no se deshace lo que se haya movido después.
  const vuelve = previo && forma(quitar(previo, nombre)) === forma(arbol);
  disponer(vuelve ? previo : juntar(arbol, nombre, LADO_PROPIO[nombre], PARTE_DE_LADO));
}

/* Cómo quedaría la vista al soltar ahí la sección, o null si ahí no se puede. */
function propuesta(nombre, { clientX, clientY }) {
  const marco = vista.getBoundingClientRect();
  const [px, py] = [clientX - marco.left, clientY - marco.top];
  if (px < 0 || py < 0 || px > marco.width || py > marco.height) return null;
  const resto = quitar(arbol, nombre);
  if (!resto) return null;
  const alBorde = Object.entries({ izquierda: px, derecha: marco.width - px, arriba: py, abajo: marco.height - py })
    .sort(([, a], [, b]) => a - b)[0];
  if (alBorde[1] < BORDE_PX) return juntar(resto, nombre, alBorde[0], PARTE_DE_LADO);
  const [x, y] = [px / marco.width, py / marco.height];
  let bajo = null;
  trazar(arbol, ENTERA, (hoja, c) => {
    if (x >= c.x && x <= c.x + c.ancho && y >= c.y && y <= c.y + c.alto) bajo = { hoja, c };
  });
  if (!bajo || bajo.hoja === nombre) return null;
  const { hoja, c } = bajo;
  const [dx, dy] = [(x - c.x) / c.ancho - 0.5, (y - c.y) / c.alto - 0.5];
  if (estaPuesta(nombre) && Math.max(Math.abs(dx), Math.abs(dy)) < CENTRO) {
    return rehacer(arbol, (n) => ({ [nombre]: hoja, [hoja]: nombre }[n] ?? n));
  }
  const lado = Math.abs(dx) > Math.abs(dy) ? (dx < 0 ? "izquierda" : "derecha") : dy < 0 ? "arriba" : "abajo";
  return rehacer(resto, (n) => (n === hoja ? juntar(n, nombre, lado) : n));
}

/* Tomar, arrastrar y soltar una sección. Mientras viaja se ve el sitio exacto que ocuparía. */
function agarrable(nodo, nombre) {
  nodo.addEventListener("pointerdown", (inicio) => {
    if (inicio.button) return;
    inicio.preventDefault();
    let viajera = null;
    let destino = null;
    seguirPuntero(inicio, {
      mover(e) {
        if (!viajera) {
          viajera = crear("div", { id: "fantasma", className: "capsula" }, dibujar(nombre), NOMBRES[nombre]);
          document.body.append(viajera);
          document.body.dataset.acoplando = nombre;
        }
        viajera.style.translate = `${e.clientX + 12}px ${e.clientY + 12}px`;
        destino = propuesta(nombre, e);
        $("sitio-libre").hidden = !destino;
        if (destino) trazar(destino, ENTERA, (n, caja) => { if (n === nombre) encuadrar($("sitio-libre"), caja); });
      },
      soltar(e, movido, cancelado) {
        if (!movido) return;
        callarClic();
        viajera.remove();
        delete document.body.dataset.acoplando;
        $("sitio-libre").hidden = true;
        if (destino && !cancelado) disponer(destino);
      },
    });
  });
}

function valido(n, vistas = new Set()) {
  if (typeof n === "string") return secciones.has(n) && !vistas.has(n) && Boolean(vistas.add(n));
  return [FILA, COLUMNA].includes(n?.sentido) && n.reparto > 0 && n.reparto < 1 && n.partes?.length === 2
    && n.partes.every((x) => valido(x, vistas));
}

function recordada() {
  try {
    const guardada = JSON.parse(localStorage.getItem(CLAVE));
    return valido(guardada) ? guardada : null;
  } catch {
    return null;
  }
}

/* `cambio()` se llama cada vez que se pone, se quita o se mueve una sección. */
export function iniciarAcople(cambio) {
  for (const [nombre, nodo] of secciones) {
    const capsula = crear("button", { type: "button", className: "capsula" }, dibujar(nombre),
      crear("span", { textContent: NOMBRES[nombre] }));
    capsula.ariaLabel = NOMBRES[nombre];
    capsula.onclick = () => (estaPuesta(nombre) ? cerrar(nombre) : abrir(nombre));
    capsulas.set(nombre, capsula);
    agarrable(capsula, nombre);
    agarrable(nodo.querySelector(".titulo-seccion"), nombre);
    nodo.querySelector(".cerrar-seccion").onclick = () => cerrar(nombre);
  }
  $("capsulas").append(...Object.keys(NOMBRES).map((nombre) => capsulas.get(nombre)));
  disponer(recordada() ?? DE_SERIE);
  alCambiar = cambio;
}
