/* Las carpetas en el panel: un bloque a la izquierda de los grupos que contienen, con su nombre en
   vertical. Los que están seguidos comparten bloque, y uno dentro de otro suma otra columna.

   Los grupos se eligen como los archivos: clic, Ctrl, Mayús con clic o con las flechas, Ctrl+A, Esc o
   rodeándolos. Pulsar un bloque elige todo lo que hay debajo. Con lo elegido se crea una carpeta, o se
   arrastra: al bloque de otra, para meterlo en ella, o entre dos grupos, para cambiarlo de sitio. Estar
   juntos en la lista y ser de la misma carpeta son cosas distintas. */

import { iniciarViaje, seguirPuntero } from "./arrastre.js";
import { $, avisar, crear, hayDialogo, intentar, pedir } from "./comun.js";
import { enPanel, recuadro, suma } from "./seleccion.js";

const COLORES = 7;
const FILAS = "nav .grupo[data-agrupable]";

/* Por su número. */
let grupos = new Map();
/* Los que contiene cada carpeta. */
let contenidos = new Map();
const elegidos = new Set();
let ancla = null;
let extremo = null;
let abierto = null;
let acciones = {};

/* `elegir(numero)` abre un grupo; `enOrden()` da todos los que se pueden mover, como están en la lista;
   `alCambiar(numero, colocados)` se llama al guardar un cambio: con la carpeta recién creada, si la hay,
   y diciendo si el orden pasa a ser el puesto a mano. */
export function iniciarJerarquia(suyas) {
  acciones = suyas;
}

export function recibirGrupos(lista) {
  grupos = new Map(lista.map((g) => [g.grupo, g]));
  contenidos = Map.groupBy(lista, (g) => g.padre);
  for (const n of elegidos) if (!grupos.has(n)) elegidos.delete(n);
}

/* Las carpetas en las que está, de fuera hacia dentro. */
function ascendientes(g) {
  const cadena = [];
  for (let padre = grupos.get(g.padre); padre; padre = grupos.get(padre.padre)) cadena.unshift(padre);
  return cadena;
}

const hijos = (numero) => contenidos.get(numero) ?? [];
const descendientes = (numero) => hijos(numero).flatMap((g) => [g.grupo, ...descendientes(g.grupo)]);
export const cuantosDentro = (g) => hijos(g.grupo).length;

/* Una carpeta ya se ve en su bloque. Solo tiene además fila propia si hay archivos en su raíz, o si no
   queda nadie dentro que lo enseñe. */
export const tieneFila = (g) => !g.carpeta || g.archivos > 0 || !cuantosDentro(g);

/* El sitio de cada grupo en el orden puesto a mano. Una carpeta que aún no lo tiene va delante de los
   suyos; lo que ha llegado después de ordenar, al final. */
export function lugarDe(g) {
  if (g.lugar !== null || !g.carpeta) return g.lugar ?? Infinity;
  return Math.min(...hijos(g.grupo).map(lugarDe)) - 0.5;
}

/* Envuelve las filas en los bloques de sus carpetas. Cada una es { g, nodo }. */
export function conBloques(filas) {
  const orden = [...grupos.values()].filter((g) => g.carpeta).map((g) => g.grupo);
  const envolver = (suyas, nivel) => {
    const nodos = [];
    for (let i = 0; i < suyas.length;) {
      const { cadena: { [nivel]: carpeta }, nodo } = suyas[i];
      if (!carpeta) {
        nodos.push(nodo);
        i += 1;
        continue;
      }
      const resto = suyas.findIndex((f, j) => j > i && f.cadena[nivel] !== carpeta);
      const fin = resto < 0 ? suyas.length : resto;
      nodos.push(crear("div", { className: "carpeta" }, bloque(carpeta, orden.indexOf(carpeta.grupo)),
        crear("div", { className: "alero" }, ...envolver(suyas.slice(i, fin), nivel + 1))));
      i = fin;
    }
    return nodos;
  };
  return envolver(filas.map(({ g, nodo }) => (
    { nodo, cadena: [...ascendientes(g), ...(g.carpeta ? [g] : [])] })), 0);
}

function bloque(g, puesto) {
  const cuantos = cuantosDentro(g);
  const nodo = crear("button", {
    type: "button", className: "bloque", ariaLabel: `Carpeta ${g.nombre}`,
    title: `${g.nombre}: ${cuantos === 1 ? "1 grupo" : `${cuantos} grupos`} dentro. Pulsa para elegirlos todos y ver los archivos de su raíz; suelta aquí un grupo para meterlo`,
  }, crear("span", { textContent: g.nombre }));
  nodo.style.setProperty("--color", `var(--serie-${1 + (puesto % COLORES)})`);
  nodo.dataset.destino = g.grupo;
  return movible(nodo, g, () => acciones.elegir(g.grupo));
}

/* Elegir */

const filas = () => [...document.querySelectorAll(FILAS)];
const numeroDe = (nodo) => Number(nodo.dataset.destino);

function elegir(numeros) {
  elegidos.clear();
  // Una carpeta va siempre con todo lo que contiene.
  for (const n of numeros) for (const x of [n, ...descendientes(n)]) elegidos.add(x);
  pintarElegidos();
}

function alternar(numero) {
  if (!elegidos.has(numero)) {
    elegir([...elegidos, numero]);
    return;
  }
  // Si le falta alguien, la carpeta ya no está elegida entera.
  for (const x of [numero, ...descendientes(numero), ...ascendientes(grupos.get(numero)).map((g) => g.grupo)]) {
    elegidos.delete(x);
  }
  pintarElegidos();
}

function elegirSolo(numero) {
  ancla = extremo = numero;
  elegir([numero]);
}

function elegirTramo(numero, ademas = []) {
  const orden = [...new Set(filas().map(numeroDe))];
  if (!orden.includes(ancla)) ancla = orden.includes(abierto) ? abierto : numero;
  extremo = numero;
  // Desde un bloque, hasta la primera de sus filas.
  const lugar = (n) => orden.findIndex((x) => x === n || descendientes(n).includes(x));
  const [desde, hasta] = [lugar(ancla), lugar(extremo)].sort((a, b) => a - b);
  elegir(conEnteros([...ademas, ...orden.slice(desde, hasta + 1), numero]));
}

/* Un bloque no está entre las filas: si se eligen todas las suyas y alguna de fuera, va él entero. */
function conEnteros(numeros) {
  const todos = new Set(numeros);
  const enteros = [...grupos.values()].filter((g) => {
    const suyos = tieneFila(g) ? [] : descendientes(g.grupo).filter((n) => tieneFila(grupos.get(n)));
    return suyos.length > 0 && suyos.every((n) => todos.has(n)) && [...todos].some((n) => !suyos.includes(n));
  });
  return [...todos, ...enteros.map((g) => g.grupo)];
}

/* Las cajas y las salas no se eligen: ni se reúnen ni se mueven. */
const esGrupo = (numero) => grupos.get(numero)?.clase === "grupo";

export function abrirEnPanel(numero) {
  if (numero === abierto) return;
  abierto = numero;
  if (!esGrupo(numero)) {
    ancla = extremo = null;
    elegir([]);
  } else elegirSolo(numero);
}

/* Los elegidos que no van ya dentro de otro. */
const cimas = () => [...elegidos].filter((n) => !elegidos.has(grupos.get(n).padre));
/* Uno solo no hace falta reunirlo, salvo que sea una carpeta que se quiere dentro de otra. */
const reunibles = () => {
  const suyos = cimas();
  return suyos.length > 1 || (suyos.length === 1 && grupos.get(suyos[0]).carpeta) ? suyos : [];
};

export function pintarElegidos() {
  // El que se está viendo ya se distingue: teñirlo a él solo no diría nada nuevo.
  const varios = elegidos.size > 1 || (elegidos.size === 1 && !elegidos.has(abierto));
  for (const nodo of document.querySelectorAll("nav [data-destino]")) {
    if (varios && elegidos.has(numeroDe(nodo))) nodo.dataset.elegido = "si";
    else delete nodo.dataset.elegido;
  }
  const cuantos = reunibles().length;
  $("nuevo").dataset.modo = cuantos ? "carpeta" : "grupo";
  $("nueva-carpeta").textContent = "＋ Nueva carpeta";
  $("nuevo").title = cuantos ? "Reúne lo seleccionado en una carpeta"
    : "Pulsa para crear un grupo vacío, o suelta aquí un archivo para crearlo con él";
}

/* Devuelve si había algo que reunir. */
export function reunir() {
  const suyos = reunibles();
  if (suyos.length) intentar(() => crearCarpeta(suyos));
  return suyos.length > 0;
}

async function crearCarpeta(numeros) {
  const { grupo } = await pedir("/api/carpetas", { grupos: numeros });
  if (esGrupo(abierto)) elegirSolo(abierto);
  else elegir([]);
  await acciones.alCambiar(grupo, false);
}

document.addEventListener("keydown", (e) => {
  if (!enPanel() || e.target.closest?.("input:not([type=checkbox]), select, textarea")
    || document.body.dataset.arrastrando || hayDialogo()) return;
  if (e.key === "Escape" && !document.querySelector(":popover-open:not([popover=manual])")) elegir([]);
  if (suma(e) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "a") {
    e.preventDefault();
    elegir(conEnteros(filas().map(numeroDe)));
  }
  const paso = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[e.key];
  if (!paso || !e.shiftKey || suma(e) || e.altKey) return;
  e.preventDefault();
  const orden = [...new Set(filas().map(numeroDe))];
  if (!orden.length) return;
  const lugar = orden.findIndex((n) => n === extremo || descendientes(extremo).includes(n));
  const destino = orden[lugar < 0 ? 0 : Math.max(0, Math.min(lugar + paso, orden.length - 1))];
  elegirTramo(destino);
  filas().find((nodo) => numeroDe(nodo) === destino).scrollIntoView({ block: "nearest" });
});

let previos = [];
for (const id of ["fijados", "lista", "resultados"]) {
  recuadro($(id), $(id), {
    nodos: ".grupo[data-agrupable]",
    empezar: (sumar) => { previos = sumar ? [...elegidos] : []; return previos.length > 0; },
    abarcar: (nodos) => elegir(conEnteros([...previos, ...nodos.map(numeroDe)])),
    vaciar: () => elegir([]),
  });
}

/* Arrastrar */

/* Un clic elige, y sin teclas además lo abre; al arrastrarlo viajan todos los elegidos. */
export function movible(nodo, g, abrir) {
  let arrastrado = false;
  nodo.addEventListener("click", (e) => {
    if (e.target.closest(".accion")) return;
    if (arrastrado) {
      arrastrado = false;
      return;
    }
    if (g.clase !== "grupo") {
      if (e.shiftKey || suma(e)) avisar(`«${g.nombre}» siempre está aparte: no se agrupa ni se mueve.`);
      else abrir();
    } else if (e.shiftKey) elegirTramo(g.grupo, suma(e) ? [...elegidos] : []);
    else if (suma(e)) {
      ancla = extremo = g.grupo;
      alternar(g.grupo);
    } else {
      elegirSolo(g.grupo);
      abrir();
    }
  });
  nodo.addEventListener("mousedown", (e) => { if (e.shiftKey) e.preventDefault(); });
  if (g.clase !== "grupo") return nodo;
  nodo.addEventListener("pointerdown", (inicio) => {
    arrastrado = false;
    if (inicio.button || inicio.target.closest(".accion")) return;
    let viaje = null;
    seguirPuntero(inicio, {
      mover(e) {
        arrastrado = true;
        viaje ??= empezarViaje(g, suma(inicio));
        viaje.seguir(e);
      },
      soltar(e, movido, cancelado) {
        // El clic llega justo después de soltar, si llega.
        setTimeout(() => { arrastrado = false; });
        if (viaje) viaje.soltar(e, cancelado);
      },
    });
  });
  return nodo;
}

function empezarViaje(g, sumar) {
  if (!elegidos.has(g.grupo)) {
    if (sumar) alternar(g.grupo);
    else elegirSolo(g.grupo);
  }
  const suyos = cimas();
  const padres = [...new Set(suyos.map((n) => grupos.get(n).padre))];
  const deFuera = padres.every((p) => p === null);
  $("nueva-carpeta").textContent = deFuera ? "＋ Nueva carpeta"
    : padres.length === 1 ? `Sacar de «${grupos.get(padres[0]).nombre}»` : "Sacar de sus carpetas";
  const nombre = grupos.get(suyos[0]).nombre;
  const viaje = iniciarViaje({
    imagen: g.portada, texto: suyos.length > 1 ? `${suyos.length} grupos` : nombre, tipos: ["grupos"],
    buscar: (debajo) => recibe(debajo, suyos), modo: ladoDe,
  });
  return {
    seguir: viaje.seguir,
    soltar(e, cancelado) {
      const destino = viaje.terminar(!cancelado);
      pintarElegidos();
      if (destino) intentar(() => soltarEn(destino, e, suyos, deFuera));
    },
  };
}

const seccion = (nodo) => nodo.closest("#fijados, #lista")?.id;

/* Dónde se pueden soltar: el bloque de una carpeta que no sea de ellos, el botón de arriba o el hueco
   entre dos grupos. En una búsqueda no hay sitios: el orden es el de los resultados. */
function recibe(debajo, suyos) {
  const bajo = debajo?.closest("#nuevo, .bloque, nav .grupo[data-agrupable]");
  if (!bajo || bajo.id === "nuevo") return bajo ?? null;
  if (elegidos.has(numeroDe(bajo))) return null;
  if (bajo.classList.contains("bloque")) return bajo;
  const vistos = filas().filter((nodo) => elegidos.has(numeroDe(nodo)));
  return seccion(bajo) && vistos.every((nodo) => seccion(nodo) === seccion(bajo)) && suyos.length ? bajo : null;
}

function ladoDe(nodo, punto) {
  if (!nodo.matches(".grupo")) return "destino";
  const caja = nodo.getBoundingClientRect();
  return punto.clientY < caja.top + caja.height / 2 ? "antes" : "despues";
}

async function soltarEn(destino, e, suyos, deFuera) {
  if (destino.id === "nuevo") {
    if (deFuera) await crearCarpeta(suyos);
    else {
      await pedir("/api/colocar", { grupos: suyos, sacar: true });
      await acciones.alCambiar(null, false);
    }
    return;
  }
  const cuerpo = { grupos: suyos };
  let vecino = numeroDe(destino);
  let lado = ladoDe(destino, e);
  if (lado === "destino") {
    cuerpo.carpeta = vecino;
    // Se queda donde se ha soltado: al final de ese bloque.
    const ultimo = seccion(destino) && [...destino.parentElement.querySelectorAll(".grupo")]
      .map(numeroDe).findLast((n) => !elegidos.has(n));
    [vecino, lado] = [ultimo, "despues"];
  }
  if (vecino) {
    const orden = acciones.enOrden();
    const resto = orden.filter((n) => !elegidos.has(n));
    cuerpo.orden = resto.toSpliced(
      resto.indexOf(vecino) + (lado === "despues" ? 1 : 0), 0, ...orden.filter((n) => elegidos.has(n)));
  }
  await pedir("/api/colocar", cuerpo);
  await acciones.alCambiar(null, Boolean(cuerpo.orden));
}
